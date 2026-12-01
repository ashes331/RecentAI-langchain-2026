"""M0 업로드 에코 테스트.

슬랙에 올린 PDF를 봇이 내려받을 수 있는지만 확인하는 최소한의 봇이다. RAG 코드는 없다.
확인하는 것: (1) file_shared 이벤트가 오는가  (2) files.info가 되는가
            (3) 다운로드 주소의 호스트가 무엇인가  (4) 내려받은 내용이 PDF인가
"""
import json
import logging
import os
import time
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk.errors import SlackApiError

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("echo")

BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
APP_TOKEN = os.environ["SLACK_APP_TOKEN"]

# token_verification_enabled 기본값이 True라서, 시작할 때 토큰이 틀리면 바로 오류가 난다.
app = App(token=BOT_TOKEN)

SEEN = []  # 최근에 처리한 file_id. 같은 이벤트가 다시 와도 한 번만 처리하려는 용도


def find_share_ts(file_obj, channel_id):
    """files.info의 shares에서 이 채널의 (메시지 ts, thread_ts)를 찾는다. 없으면 (None, None).
    스레드 안에서 올린 파일이면 thread_ts가 있을 것이다. 이 값이 실제로 있는지가 ③ 시험에서 알고 싶은 것."""
    shares = file_obj.get("shares") or {}
    for kind in ("public", "private"):
        for ch, items in (shares.get(kind) or {}).items():
            if ch == channel_id and items:
                return items[0].get("ts"), items[0].get("thread_ts")
    return None, None


def get_file_info(client, file_id):
    """업로드 직후에는 shares가 비어 있을 수 있어서 몇 번 다시 조회한다.
    (이 지연이 실제로 생기는지가 이 테스트로 알고 싶은 것 중 하나다.)"""
    waits = [0, 2, 4, 8]
    info = None
    for n, wait in enumerate(waits, 1):
        time.sleep(wait)
        info = client.files_info(file=file_id)["file"]
        if info.get("shares"):
            return info, n
    return info, len(waits)


def try_download(url):
    """Bearer 토큰으로 내려받는다. 리다이렉트는 따라가지 않고 기록만 한다."""
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {BOT_TOKEN}"},
        allow_redirects=False,
        timeout=30,
    )
    location = resp.headers.get("Location")
    return {
        "host": urlparse(url).hostname,
        "status": resp.status_code,
        "content_type": resp.headers.get("Content-Type", ""),
        "redirect_host": urlparse(location).hostname if location else None,
        "n_bytes": len(resp.content),
        "is_pdf": resp.content[:4] == b"%PDF",
    }


@app.event("file_shared")
def on_file_shared(event, client):
    file_id = event.get("file_id")
    channel_id = event.get("channel_id")
    # 토큰은 payload에 들어 있지 않으므로 그대로 출력해도 된다.
    log.info("file_shared payload: %s", json.dumps(event, ensure_ascii=False))

    if file_id in SEEN:
        log.info("이미 처리한 file_id라서 무시: %s", file_id)
        return
    SEEN.append(file_id)
    del SEEN[:-100]

    post = {"channel": channel_id}
    try:
        info, tries = get_file_info(client, file_id)
        shares = info.get("shares") or {}
        log.info(
            "files.info: name=%s size=%s mimetype=%s is_external=%s shares_keys=%s 시도=%s",
            info.get("name"), info.get("size"), info.get("mimetype"),
            info.get("is_external"), list(shares.keys()), tries,
        )
        ts, parent_ts = find_share_ts(info, channel_id)
        log.info("shares 위치: ts=%s thread_ts=%s (thread_ts가 있으면 스레드 안에서 올린 것)", ts, parent_ts)
        # 답글의 ts를 thread_ts로 쓰면 안 되므로, 스레드 안의 업로드면 부모(thread_ts)를 우선한다.
        if parent_ts or ts:
            post["thread_ts"] = parent_ts or ts

        url = info.get("url_private_download") or info.get("url_private")
        res = try_download(url) if url else None
        log.info("download: %s", res)

        lines = [
            "✅ 받았습니다",
            f"• 파일: {info.get('name')} ({info.get('size')} bytes, {info.get('mimetype')})",
            f"• shares에서 메시지 위치 찾음: {'예' if ts else '아니오'} (조회 {tries}회), 스레드 안에서 올림: {'예' if parent_ts else '아니오'}",
        ]
        if res is None:
            lines.append("• 다운로드 주소가 없습니다 (url_private_download 없음)")
        else:
            lines += [
                f"• 다운로드 주소 호스트: {res['host']}",
                f"• 응답: HTTP {res['status']}, {res['content_type']}, {res['n_bytes']} bytes",
                f"• 리다이렉트 호스트: {res['redirect_host'] or '없음'}",
                f"• PDF 시그니처(%PDF): {'OK' if res['is_pdf'] else 'NO'}",
            ]
        client.chat_postMessage(text="\n".join(lines), **post)
    except SlackApiError as e:
        log.exception("슬랙 API 오류")
        _safe_post(client, post, f"❌ 슬랙 API 오류: {e.response.get('error')}")
    except Exception as e:  # 테스트용이라 모든 오류를 로그와 채널에 남긴다
        log.exception("처리 중 오류")
        _safe_post(client, post, f"❌ 오류: {type(e).__name__}: {e}")


def _safe_post(client, post, text):
    try:
        client.chat_postMessage(text=text, **post)
    except Exception:
        log.exception("오류 안내 전송도 실패")


@app.event("app_mention")
def on_mention(event, say):
    log.info("app_mention: %s", json.dumps(event, ensure_ascii=False))
    say(text=f"멘션 받았습니다: {event.get('text', '')}", thread_ts=event.get("thread_ts") or event["ts"])


if __name__ == "__main__":
    # 시작할 때 토큰이 가진 권한을 확인한다. files:read가 목록에 있어야 한다.
    auth = app.client.auth_test()
    log.info("봇 사용자=%s 워크스페이스=%s", auth.get("user"), auth.get("team"))
    log.info("토큰 권한(x-oauth-scopes)=%s", auth.headers.get("x-oauth-scopes"))
    SocketModeHandler(app, APP_TOKEN).start()
