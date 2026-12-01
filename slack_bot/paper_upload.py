"""[확장] 슬랙에 PDF 를 올리면 봇이 읽는 문서가 바뀐다 — 교수님 기준 코드는 고치지 않는다

   기준 봇(slack_agent_bot.py)은 «index_my/ 인덱스 하나»를 읽습니다. 이 파일은 그 인덱스 폴더를
   새 문서로 갈아 끼우는 일만 합니다. 질문에 답하는 일은 기준 봇이 그대로 합니다.

   처리 순서 (SPEC §6.2)
     PDF 업로드 ─▶ file_shared 이벤트 ─▶ files.info ─▶ 검사(PDF · 크기) ─▶ 다운로드(slack.com 만)
        ─▶ %PDF · 쪽 수 · 글자 확인 ─▶ 새 인덱스를 «임시 폴더»에 만든다(build_my_index 와 같은 방법)
        ─▶ 시험 검색 ─▶ 폴더 교체 ─▶ get_store.cache_clear() ─▶ 스레드에 결과

   ★ 원칙: 새 문서가 완전히 준비된 뒤에만 이전 문서를 건드린다. 중간에 실패하면 이전 문서가 그대로 남는다.

   슬랙에서 쓰는 법
     PDF 를 채널에 올린다                → 그 문서로 바뀐다 (멘션 없이 올려도 된다)
     @봇 현재 문서  (현재 논문 · 현재 파일 도 같다)  → 지금 읽는 문서 이름 · 쪽 수 · 조각 수
     @봇 기본 문서  (기본 논문 · 기본 파일 도 같다)  → my_data/ 의 PDF 로 되돌린다 (그 폴더에 PDF 가 한 개일 때)

   환경 변수 (.env)
     UPLOAD_ENABLED=1        0 이면 이 기능 전체를 끈다 (기준 봇과 똑같이 동작)
     UPLOAD_MAX_MB=20        이 크기를 넘는 PDF 는 거절
     UPLOAD_MAX_PAGES=60     이 쪽 수를 넘는 PDF 는 거절
     UPLOAD_CHANNELS=        쉼표로 구분한 채널 ID 에서 올린 것만 받는다 (비우면 봇이 들어간 모든 채널)

   ⚠️ 봇이 들어 있는 채널에서 PDF 를 올린 사람은 누구든 읽는 문서를 바꿀 수 있다. 시험용 채널에서만 쓴다.
   ⚠️ 스레드 기억(InMemorySaver)은 문서를 바꿔도 남는다. 바꾼 뒤에는 새 스레드에서 묻는다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from slack_sdk.errors import SlackApiError

load_dotenv()

from langchain_community.vectorstores import FAISS  # noqa: E402
from langchain_ollama import OllamaEmbeddings  # noqa: E402
from pypdf import PdfReader  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))  # faiss_io.py

from bot_graph import EMBED_MODEL, INDEX_DIR, get_store  # noqa: E402
from build_my_index import load_all, split  # noqa: E402  ← 같은 적재 · 분할 · metadata 를 쓴다 (--show 와 결과가 같다)
from faiss_io import load_index, save_index  # noqa: E402

log = logging.getLogger("paper_upload")


# ── 설정 ──────────────────────────────────────────────────────────
def _env_on(name: str, default: bool = True) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() not in {"0", "false", "no", "off"}


ENABLED = _env_on("UPLOAD_ENABLED", True)
MAX_MB = float(os.getenv("UPLOAD_MAX_MB", "20"))
MAX_BYTES = int(MAX_MB * 1024 * 1024)
MAX_PAGES = int(os.getenv("UPLOAD_MAX_PAGES", "60"))
MIN_CHARS = 500  # 이보다 글자가 적으면 스캔본으로 본다
CHANNELS = {c.strip() for c in os.getenv("UPLOAD_CHANNELS", "").split(",") if c.strip()}
TMP_ROOT = HERE / "uploads_tmp"  # 내려받은 PDF 가 잠깐 머무는 곳 (끝나면 지운다)
DEFAULT_DIR = HERE / "my_data"  # «기본 문서» — build_my_index.py 가 읽는 곳

_LOCK = threading.Lock()  # 업로드 · 기본 문서 복원은 한 번에 하나만
_SEEN: list[str] = []  # 이미 처리한 file_id
_SEEN_LOCK = threading.Lock()


class UploadError(Exception):
    """사용자에게 이유를 그대로 보여 줘도 되는 오류."""


# ── 작은 도구 ─────────────────────────────────────────────────────
def safe_name(name: str) -> str:
    """파일 이름은 «출처»(source)가 되어 슬랙에 그대로 나온다. 경로 문자와 제어 문자를 바꾸고 100자로 자른다."""
    name = re.sub(r'[\\/:*?"<>|`\x00-\x1f]', "_", name or "").strip(" .")
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    return (stem[:96].strip(" .") or "paper") + ".pdf"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _old_dir() -> Path:
    return INDEX_DIR.with_name(INDEX_DIR.name + "_old")


def _claim(file_id: str) -> bool:
    """같은 file_id 를 두 번 처리하지 않는다. 처음 보는 것이면 True."""
    with _SEEN_LOCK:
        if file_id in _SEEN:
            return False
        _SEEN.append(file_id)
        del _SEEN[:-200]
        return True


def read_paper_info(live: Path | None = None) -> dict | None:
    p = (live or INDEX_DIR) / "paper.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _current_source() -> str | None:
    """지금 읽는 문서의 파일 이름. paper.json 이 없으면(build_my_index.py 로 만든 처음 인덱스) 검색 1건의 source."""
    info = read_paper_info()
    if info and info.get("source"):
        return info["source"]
    try:
        hits = get_store().similarity_search("문서", k=1)
        return hits[0].metadata.get("source") if hits else None
    except (Exception, SystemExit):
        return None


def is_pdf_file(f: dict) -> bool:
    name = (f.get("name") or "").lower()
    return name.endswith(".pdf") or f.get("mimetype") == "application/pdf" or f.get("filetype") == "pdf"


# ── 슬랙 쪽 ───────────────────────────────────────────────────────
def get_file_info(client, file_id: str) -> dict:
    """files.info. 업로드 직후에는 슬랙이 파일을 아직 준비 중이라 두 가지가 일어날 수 있어 다시 조회한다.
       ① file_not_found — file_shared 이벤트가 파일이 조회 가능해지기 전에 온다 (12/1 실제로 겪음: 1.4MB PDF 에서 첫 조회 실패.
          100KB 짜리 시험 PDF 는 첫 조회에 성공했다 — 파일이 클수록 늦는 것으로 보이나 원인은 확인하지 못했다)
       ② shares 가 비어 있음 — 올린 메시지의 위치를 아직 모른다
       그 밖의 오류(권한 부족 · 토큰 오류 등)는 기다려도 소용없으니 바로 올린다."""
    waits = (0, 1, 2, 4, 8, 15)  # 최대 약 30초
    info = None
    last: SlackApiError | None = None
    for i, wait in enumerate(waits):
        time.sleep(wait)
        try:
            info = client.files_info(file=file_id)["file"]
        except SlackApiError as e:
            if (e.response.get("error") or "") != "file_not_found":
                raise
            last = e
            log.info("files.info file_not_found — 다시 시도 (%d/%d)", i + 1, len(waits))
            continue
        if info.get("shares") or i >= 3:  # shares 가 비어 있어도 4번째 조회까지만 기다린다
            break
    if info is None:
        raise last  # type: ignore[misc]
    return info


def share_location(info: dict, channel_id: str) -> tuple[str | None, str | None]:
    """(메시지 ts, 스레드 안에서 올렸다면 부모 ts). 답은 부모가 있으면 그 스레드에, 없으면 올린 메시지의 스레드에 단다 (M0 ③)."""
    shares = info.get("shares") or {}
    for kind in ("public", "private"):
        for ch, items in (shares.get(kind) or {}).items():
            if ch == channel_id and items:
                return items[0].get("ts"), items[0].get("thread_ts")
    return None, None


def download(url: str, token: str, dest: Path, max_bytes: int) -> int:
    """슬랙에서 PDF 를 내려받는다. 토큰은 slack.com 호스트에만 보내고, 리다이렉트는 따라가지 않는다."""
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (host == "slack.com" or host.endswith(".slack.com")):
        raise UploadError("다운로드 주소가 슬랙이 아니어서 받지 않았습니다.")
    total = 0
    with requests.get(url, headers={"Authorization": f"Bearer {token}"}, stream=True,
                      allow_redirects=False, timeout=(5, 60)) as resp:
        if resp.status_code != 200:
            raise UploadError(f"다운로드하지 못했습니다(HTTP {resp.status_code}).")
        with dest.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:  # 다운로드 중에도 센다 (files.info 의 size 를 믿지 않는다)
                    raise UploadError(f"파일이 너무 큽니다. 한도는 {MAX_MB:g}MB입니다.")
                f.write(chunk)
    with dest.open("rb") as f:
        if f.read(4) != b"%PDF":  # 권한이 부족하면 로그인 HTML 이 온다 — 여기서 걸린다
            raise UploadError("PDF 파일이 아니거나 내려받을 권한이 없습니다.")
    return total


# ── 인덱스 만들기 · 교체 ──────────────────────────────────────────
def count_pages(pdf: Path) -> int:
    reader = PdfReader(str(pdf))
    if reader.is_encrypted:
        raise UploadError("암호가 걸린 PDF는 읽을 수 없습니다.")
    return len(reader.pages)


def build_index(pdf: Path, out: Path, meta: dict) -> int:
    """pdf → out 폴더의 새 인덱스. build_my_index.py 와 같은 적재 · 분할 · metadata 를 쓴다. 청크 수를 돌려준다."""
    chunks = split(load_all([pdf]))
    chars = sum(len(c.page_content) for c in chunks)
    if not chunks or chars < MIN_CHARS:
        raise UploadError("글자를 읽을 수 없는 PDF입니다(스캔본일 수 있습니다).")
    emb = OllamaEmbeddings(model=EMBED_MODEL)
    store = FAISS.from_documents(chunks, emb)
    save_index(store, out)
    probe = load_index(out, emb)  # 저장한 것을 다시 읽어 검색까지 되는지 본다
    if probe is None or not probe.similarity_search(chunks[0].page_content[:40], k=1):
        raise RuntimeError("새 인덱스를 다시 읽지 못했습니다")
    info = {**meta, "chunks": len(chunks)}
    (out / "paper.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(chunks)


def swap_in(tmp: Path, live: Path) -> Path | None:
    """tmp(새 인덱스 폴더)를 live(index_my) 자리로 옮긴다. 이전 폴더 경로를 돌려준다. 실패하면 이전 문서를 되돌린다."""
    old = live.with_name(live.name + "_old")
    if old.exists():
        shutil.rmtree(old, ignore_errors=True)  # 지난번 실패의 찌꺼기
    if old.exists():  # 윈도에서 지워지지 않고 남았다면(탐색기 · 백신이 잡고 있을 때) 다른 이름을 쓴다 — 업로드를 막지 않는다
        old = live.with_name(f"{live.name}_old_{uuid.uuid4().hex[:6]}")
    had = live.exists()
    if had:
        live.rename(old)  # 1) 이전 문서를 옆으로 치운다
    try:
        tmp.rename(live)  # 2) 새 문서를 제자리로
    except OSError:
        if had:
            old.rename(live)
        raise
    return old if had else None


def install_pdf(pdf: Path, name: str, uploaded_by: str, via: str, check_pages: bool) -> str:
    """검증된 PDF 한 편을 읽는 문서로 바꾸고, 스레드에 보여 줄 완료 문구를 돌려준다. 실패하면 예외(이전 문서는 그대로)."""
    t0 = time.perf_counter()
    sha = sha256_file(pdf)
    cur = read_paper_info()
    if cur and cur.get("sha256") == sha:
        return f"이미 읽고 있는 문서입니다(`{cur.get('source', name)}`). 다시 읽지 않았습니다."

    pages = count_pages(pdf)
    if check_pages and pages > MAX_PAGES:
        raise UploadError(f"쪽 수가 많습니다({pages}쪽). 한도는 {MAX_PAGES}쪽입니다.")

    prev = _current_source()
    tmp_index = INDEX_DIR.with_name(f"index_tmp_{uuid.uuid4().hex[:8]}")
    meta = {"source": name, "sha256": sha, "pages": pages, "via": via, "uploaded_by": uploaded_by,
            "at": datetime.now().astimezone().isoformat(timespec="seconds")}
    try:
        chunks = build_index(pdf, tmp_index, meta)
        old = swap_in(tmp_index, INDEX_DIR)
    finally:
        shutil.rmtree(tmp_index, ignore_errors=True)  # 교체에 성공하면 이미 없다

    get_store.cache_clear()  # 3) 다음 질문부터 새 인덱스를 읽는다
    try:
        get_store()  # 바로 한 번 읽어서 확인
    except (Exception, SystemExit):  # ⚠️ 기준 get_store 는 인덱스가 없으면 SystemExit 을 낸다
        log.exception("교체한 인덱스를 읽지 못했다 — 이전 문서로 되돌린다")
        shutil.rmtree(INDEX_DIR, ignore_errors=True)
        if old:
            old.rename(INDEX_DIR)
        get_store.cache_clear()
        raise
    if old:
        shutil.rmtree(old, ignore_errors=True)  # 4) 이전 문서 삭제 (실패해도 다음 시작 때 정리한다)

    sec = time.perf_counter() - t0
    if via == "default":
        return f"기본 문서 `{name}` 으로 되돌렸습니다 — {pages}쪽, {chunks}개 조각 ({sec:.0f}초)."
    gone = f"이전 문서 `{prev}` 은(는) 지웠습니다. " if prev and prev != name else ""
    return (f"✅ `{name}` — {pages}쪽, {chunks}개 조각으로 저장했습니다 ({sec:.0f}초). {gone}"
            "이제 `@봇 질문` 으로 물어보세요. *새 스레드*에서 묻는 것이 좋습니다(이전 스레드는 앞 문서의 대화를 기억합니다). "
            "쪽 번호는 PDF 뷰어 기준입니다.")


def recover() -> None:
    """시작할 때: 교체 도중 봇이 꺼졌다면 이전 문서를 되돌리고 임시 폴더를 치운다."""
    old = _old_dir()
    if not INDEX_DIR.exists() and old.exists():
        old.rename(INDEX_DIR)
        log.warning("index 폴더가 없어서 %s 를 되돌렸다", old.name)
    for p in INDEX_DIR.parent.glob(f"{INDEX_DIR.name}_old*"):  # _old, _old_xxxxxx 찌꺼기
        shutil.rmtree(p, ignore_errors=True)
    for p in INDEX_DIR.parent.glob("index_tmp_*"):
        shutil.rmtree(p, ignore_errors=True)
    shutil.rmtree(TMP_ROOT, ignore_errors=True)


# ── 이벤트 처리 ───────────────────────────────────────────────────
def _poster(client, channel: str, thread: str | None):
    def post(text: str) -> str | None:
        kw = {"thread_ts": thread} if thread else {}
        return client.chat_postMessage(channel=channel, text=text, **kw)["ts"]

    def update(ts: str | None, text: str) -> None:
        if ts:
            client.chat_update(channel=channel, ts=ts, text=text)
        else:
            post(text)

    return post, update


def on_file_shared(event, client) -> None:
    file_id, channel, user = event.get("file_id"), event.get("channel_id"), event.get("user_id", "")
    if not file_id or not _claim(file_id):
        return
    if CHANNELS and channel not in CHANNELS:
        log.info("허용하지 않은 채널(%s)의 업로드는 무시", channel)
        return
    try:
        info = get_file_info(client, file_id)
    except Exception as e:
        log.exception("files.info 실패 (file_id=%s)", file_id)
        with _SEEN_LOCK:  # 같은 파일에 대한 다음 이벤트가 다시 시도할 수 있게 놓아 준다
            if file_id in _SEEN:
                _SEEN.remove(file_id)
        code = (getattr(getattr(e, "response", None), "get", lambda _k: None)("error")) or type(e).__name__
        try:  # 조용히 실패하면 사용자는 봇이 죽은 줄 안다 — 채널에 짧게 알린다
            client.chat_postMessage(channel=channel, text=f"⚠️ 올린 파일의 정보를 가져오지 못했습니다(`{code}`). "
                                                          "잠시 뒤 다시 올려 주세요. 읽고 있는 문서는 그대로입니다.")
        except Exception:
            log.exception("실패 안내를 보내지 못했다")
        return
    if not is_pdf_file(info):
        # 이미지 · 문서 등 PDF 가 아닌 파일은 조용히 넘어간다 (아무 파일에나 답하면 채널이 시끄럽다)
        log.info("PDF 가 아니라서 무시: %s", info.get("mimetype"))
        return

    ts, parent = share_location(info, channel)
    post, update = _poster(client, channel, parent or ts)
    name = safe_name(info.get("name") or "paper.pdf")

    if (info.get("size") or 0) > MAX_BYTES:
        post(f"파일이 너무 큽니다. 한도는 {MAX_MB:g}MB입니다. 읽고 있는 문서는 그대로입니다.")
        return
    if not _LOCK.acquire(blocking=False):
        post("다른 문서를 처리하고 있습니다. 끝난 뒤 다시 올려 주세요.")
        return
    tmp_dir = TMP_ROOT / uuid.uuid4().hex
    holder = None
    try:
        holder = post(f"⏳ `{name}` 을(를) 읽는 중입니다… 끝나면 이 메시지를 고칩니다.")
        tmp_dir.mkdir(parents=True, exist_ok=True)
        pdf = tmp_dir / name
        download(info.get("url_private_download") or info.get("url_private"), client.token, pdf, MAX_BYTES)
        msg = install_pdf(pdf, name, user, via="upload", check_pages=True)
    except UploadError as e:
        msg = f"{e} 읽고 있는 문서는 그대로입니다."
    except (Exception, SystemExit) as e:  # 봇은 계속 살아 있어야 한다. 전문은 콘솔에만 남긴다
        log.exception("업로드 처리 실패 (file_id=%s)", file_id)
        msg = f"⚠️ 처리하지 못했습니다 — `{type(e).__name__}`. 읽고 있는 문서는 그대로입니다."
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        _LOCK.release()
    try:
        update(holder, msg)
    except Exception:
        log.exception("결과 안내를 보내지 못했다")


def describe_current() -> str:
    info = read_paper_info()
    if info:
        who = f", <@{info['uploaded_by']}> 이(가) 올림" if info.get("uploaded_by") and info.get("via") == "upload" else ""
        when = str(info.get("at", ""))[:16].replace("T", " ")
        return (f"지금 읽는 문서: `{info.get('source', '?')}` ({info.get('pages', '?')}쪽, {info.get('chunks', '?')}개 조각"
                f"{who}{', ' + when if when else ''})")
    src = _current_source()
    return f"지금 읽는 문서: `{src}`" if src else "지금 읽는 문서를 확인하지 못했습니다."


def reset_to_default(user: str) -> str:
    pdfs = sorted(DEFAULT_DIR.glob("*.pdf")) if DEFAULT_DIR.is_dir() else []
    if len(pdfs) != 1:
        return f"기본 문서로 되돌리려면 `my_data/` 에 PDF 가 정확히 한 개 있어야 합니다(지금 {len(pdfs)}개)."
    pdf = pdfs[0]
    return install_pdf(pdf, pdf.name, user, via="default", check_pages=False)


_NOUN = r"(?:문서|논문|파일)"
_CURRENT = re.compile(rf"(?:현재|지금)(?: 읽는| 읽고 있는)? ?{_NOUN}(?: 뭐야| 알려줘| 보여줘)?[?]?")
_DEFAULT = re.compile(rf"(?:기본|처음) ?{_NOUN}(?:(?:으)?로)?(?: 되돌려줘| 되돌려| 복원| 복원해줘)?")


def _command(text: str) -> str | None:
    t = re.sub(r"\s+", " ", re.sub(r"<@[A-Z0-9]+>\s*", "", text or "")).strip()
    # «문서» 가 기본 낱말이고, «논문» · «파일» 도 같은 뜻으로 받는다 (사람들이 «현재 문서» 라고도 «현재 논문» 이라고도 치므로).
    # 정확히 이 모양일 때만 명령이다 — «현재 문서의 보증 기간은?» 같은 질문은 명령이 아니다.
    if _CURRENT.fullmatch(t):
        return "current"
    if _DEFAULT.fullmatch(t):
        return "default"
    return None


def _run_command(kind: str, event: dict, client) -> None:
    channel = event["channel"]
    post, update = _poster(client, channel, event.get("thread_ts") or event["ts"])
    try:
        if kind == "current":
            post(describe_current())
            return
        if not _LOCK.acquire(blocking=False):
            post("다른 문서를 처리하고 있습니다. 끝난 뒤 다시 시도해 주세요.")
            return
        holder = None
        try:
            holder = post("⏳ 기본 문서로 되돌리는 중입니다…")
            msg = reset_to_default(event.get("user", ""))
        except UploadError as e:
            msg = f"{e} 읽고 있는 문서는 그대로입니다."
        except (Exception, SystemExit) as e:
            log.exception("기본 문서 복원 실패")
            msg = f"⚠️ 처리하지 못했습니다 — `{type(e).__name__}`. 읽고 있는 문서는 그대로입니다."
        finally:
            _LOCK.release()
        update(holder, msg)
    except Exception:
        log.exception("명령 처리 실패: %s", kind)


def _mention_with_files(event: dict, client) -> None:
    """PDF 를 올리면서 멘션한 메시지. PDF 는 file_shared 가 처리하므로, 여기서는 PDF 가 하나도 없을 때만 안내한다."""
    files = event.get("files") or []
    if files and not any(is_pdf_file(f) for f in files):
        _, update = _poster(client, event["channel"], event.get("thread_ts") or event["ts"])
        update(None, "PDF 파일만 읽을 수 있습니다. 읽고 있는 문서는 그대로입니다.")


def intercept_mention(event: dict, client) -> bool:
    """멘션 이벤트를 기준 봇의 질문 처리로 넘기지 말아야 하면 True (업로드가 켜져 있을 때만).
       ① 파일이 붙은 멘션 — «이 문서로 바꿔줘» 같은 글을 질문으로 검색하지 않는다 (M0-7: 파일 첨부 멘션에도 app_mention 이 온다)
       ② `현재 문서` · `기본 문서` 명령
       오래 걸릴 수 있어서 별도 스레드로 처리한다 (이 함수는 소켓 이벤트를 받는 쪽에서 불리므로 오래 막으면 안 된다)."""
    if not ENABLED:
        return False
    if event.get("files"):
        if not CHANNELS or event.get("channel") in CHANNELS:
            threading.Thread(target=_mention_with_files, args=(event, client), daemon=True).start()
        return True
    kind = _command(event.get("text", ""))
    if kind:
        threading.Thread(target=_run_command, args=(kind, event, client), daemon=True).start()
        return True
    return False


def register(app) -> bool:
    """업로드 기능을 켠다. UPLOAD_ENABLED=0 이면 아무것도 하지 않고 False."""
    if not ENABLED:
        print("업로드     : 꺼짐 (UPLOAD_ENABLED=0)")
        return False
    recover()
    app.event("file_shared")(on_file_shared)
    where = f" · 채널 {', '.join(sorted(CHANNELS))}만" if CHANNELS else ""
    print(f"업로드     : 켜짐 (PDF 최대 {MAX_MB:g}MB · {MAX_PAGES}쪽{where})")
    return True
