"""논문 2 평가 — eval_default_extra_questions.csv 의 질문을 슬랙 없이 봇의 두뇌(Brain.ask)로 돌린다.

실행 (slack_bot/ 에서):  PYTHONUTF8=1 ../venv/Scripts/python eval_default_extra.py --tag before
결과: eval_default_extra_results_<태그>.csv (utf-8-sig). 같은 이름이 있으면 덮어쓰지 않고 멈춘다.
질문·정답은 CSV 에만 있다. 이 파일에는 논문 내용을 적지 않는다.
"""

import argparse
import csv
import json
import re
import time
import urllib.request

import bot_graph as B

EXPECTED_SOURCE = "새싹이_사용설명서.pdf"  # 다른 논문이 올라가 있으면 돌리지 않는다
QUESTIONS = B.HERE / "eval_default_extra_questions.csv"
OLLAMA = "http://localhost:11434"
COLUMNS = ["id", "질문", "경로", "status", "답", "📚근거", "근거쪽", "상위3쪽", "상위3거리", "소요초", "오류"]
SAME_THREAD = {"F01b": "F01a"}  # 같은 스레드에서 이어 묻는 행


def clean(qid: str, text: str) -> str:
    prefix = {"F01a": "(스레드 시작)", "F01b": "(같은 스레드)"}.get(qid, "")
    return text.strip().removeprefix(prefix).strip() if prefix else text


def precheck(out) -> list:
    """돌려도 되는 상태인지 확인하고 질문 행을 돌려준다. 아니면 멈춘다."""
    paper = B.INDEX_DIR / "paper.json"
    source = json.loads(paper.read_text(encoding="utf-8")).get("source") if paper.exists() else None
    print(f"인덱스 {B.INDEX_DIR.name}/ · paper.json source: {source}")
    if source != EXPECTED_SOURCE:
        raise SystemExit(f"멈춤: source 가 {EXPECTED_SOURCE} 가 아닙니다.")
    if out.exists():
        raise SystemExit(f"멈춤: 결과 파일이 이미 있습니다 — {out}")
    try:
        urllib.request.urlopen(OLLAMA, timeout=5).close()
    except OSError as e:
        raise SystemExit(f"멈춤: Ollama 에 연결하지 못했습니다 ({type(e).__name__}). ollama 를 켜 주세요.") from None
    B.get_store()  # 질문을 돌리기 전에 인덱스를 읽어 둔다 (실행 중 업로드로 논문이 섞이지 않게)
    with QUESTIONS.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    ids = [r["id"] for r in rows]
    assert ids and len(ids) == len(set(ids)), "id 가 비었거나 겹칩니다"
    for later, first in SAME_THREAD.items():
        assert later not in ids or (first in ids and ids.index(first) < ids.index(later)), f"{first} 가 {later} 보다 먼저여야 합니다"
    return rows


def run_one(brain, qid: str, question: str) -> dict:
    row = dict.fromkeys(COLUMNS, "") | {"id": qid, "질문": question}
    errors = []
    start = time.perf_counter()
    try:
        r = brain.ask(f"p2-{SAME_THREAD.get(qid, qid)}", question, user="eval")
        sources = r.get("sources") or []
        pages = [m.group(1) for s in sources if (m := re.search(r" p\.(\d+)$", s))]
        row |= {"경로": " → ".join(r["path"]), "status": r["status"], "답": r.get("answer", ""),
                "📚근거": "  /  ".join(sources), "근거쪽": ",".join(pages), "소요초": f"{r['sec']:.1f}"}
    except Exception as e:  # 한 질문이 실패해도 다음으로 간다
        row |= {"status": "error", "소요초": f"{time.perf_counter() - start:.1f}"}
        errors.append(f"ask: {type(e).__name__}: {e}")
    if qid.startswith("E"):
        try:
            found = B.search_raw(question, k=3)
            print(f"  [검색 모드] {' / '.join(B.source_of(d) + f' ({s:.2f})' for d, s in found)}")
            row |= {"상위3쪽": ",".join(str(d.metadata.get("page", "?")) for d, _ in found),
                    "상위3거리": ",".join(f"{s:.2f}" for _, s in found)}
            other = {d.metadata.get("source") for d, _ in found} - {EXPECTED_SOURCE}
            if other:
                errors.append(f"search: 다른 source {other}")
        except Exception as e:
            errors.append(f"search: {type(e).__name__}: {e}")
    return row | {"오류": " | ".join(errors)}


def summary(rows: list) -> None:
    nodes = [r["경로"].split(" → ") for r in rows]
    to_search = sum("search" in n for n in nodes)
    to_general = sum("general" in n for n in nodes)
    secs = [float(r["소요초"]) for r in rows]
    failed = [r["id"] for r in rows if r["오류"]]
    print(f"\n── 요약 ──\n질문 {len(rows)}개")
    print(f"경로: search {to_search} / general {to_general} / 그 밖 {len(rows) - to_search - to_general}")
    print(f"소요: 평균 {sum(secs) / len(secs):.1f}초 / 최대 {max(secs):.1f}초")
    print(f"실패: {len(failed)}" + (f" ({', '.join(failed)})" if failed else ""))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="before")
    tag = ap.parse_args().tag
    if not re.fullmatch(r"[\w-]+", tag):
        raise SystemExit("멈춤: 태그에는 글자·숫자·_·- 만 쓸 수 있습니다.")
    out = B.HERE / f"eval_default_extra_results_{tag}.csv"
    questions = precheck(out)

    brain = B.Brain(use_mcp=False).start()
    rows = []
    try:
        with out.open("x", encoding="utf-8-sig", newline="") as f:  # x: 이미 있으면 덮어쓰지 않는다
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            for q in questions:
                print(f"\n[{q['id']}]")
                rows.append(run_one(brain, q["id"], clean(q["id"], q["입력할 질문"])))
                w.writerow(rows[-1])
                f.flush()
    finally:
        brain.close()
    summary(rows)
    print(f"저장: {out}")


if __name__ == "__main__":
    main()
