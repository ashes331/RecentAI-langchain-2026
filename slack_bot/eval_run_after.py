"""평가 실행 — eval_questions.csv 20문항 × 2회, followup_pairs.csv 6쌍, 일반 갈래 확인 2문항.

실행 (slack_bot/ 에서):  BOT_INDEX=../index_my_backup_1201 PYTHONUTF8=1 ../venv/Scripts/python eval_run_after.py
결과: eval_results_after.csv, eval_pairs_results_after.csv (UTF-8 BOM). 채점 열은 보조용이고 최종 채점은 사람이 한다.

봇은 터미널 DEMO 와 같은 Brain.ask() 로 부른다. Brain.ask() 는 조각의 chunk_id·거리를 돌려주지 않으므로,
그래프 상태에 남은 «마지막 검색어» 로 search_raw() 를 한 번 더 불러 얻고, 봇의 📚 근거와 같은지 대조한다.
"""

import contextlib
import csv
import io
import re
from decimal import Decimal
from pathlib import Path

import bot_graph as B

HERE = Path(__file__).resolve().parent

# 논문 1 인덱스가 아니거나 결과 파일이 이미 있으면 아무것도 돌리지 않는다
EXPECTED_SOURCE, EXPECTED_CHUNKS = "실험용논문1.pdf", 42
_docs = list(B.get_store().docstore._dict.values())
_sources = {d.metadata.get("source") for d in _docs}
print(f"인덱스 {B.INDEX_DIR} · 청크 {len(_docs)} · source {_sources}")
if _sources != {EXPECTED_SOURCE} or abs(len(_docs) - EXPECTED_CHUNKS) > 2:
    raise SystemExit("멈춤: 논문 1 인덱스가 아닙니다.")
for _name in ("eval_results_after.csv", "eval_pairs_results_after.csv"):
    if (HERE / _name).exists():
        raise SystemExit(f"멈춤: 결과 파일이 이미 있습니다 — {_name}")


def read(name: str) -> list:
    with open(HERE / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# 논문에 따라 달라지는 값은 커밋하지 않는 CSV 에서 읽는다 (인덱스를 바꾸면 eval_ref_chunks.csv 를 다시 만든다)
_refs = read("eval_ref_chunks.csv")
PURE_REF = {int(r["chunk_id"]) for r in _refs if r["kind"] == "pure"}
MIXED_REF = {int(r["chunk_id"]) for r in _refs if r["kind"] == "mixed"}
NEED_ALL = {q["id"] for q in read("eval_questions.csv") if "모두 필요" in q["note"]}  # gold_pages 가 모두 있어야 hit


def numbers(text: str) -> set:
    text = re.sub(r"\S*\.pdf|p\.\s*\d+", " ", text)  # 출처 표기의 숫자는 뺀다
    return {Decimal(t.replace(",", "")) for t in re.findall(r"(?<![A-Za-z\d.])\d+(?:,\d{3})*(?:\.\d+)?", text)}


def hit(qid: str, gold: str, pages: list):
    g = {int(x) for x in gold.split(",") if x.strip()}
    if not g:
        return ""
    return int(g <= set(pages) if qid in NEED_ALL else bool(g & set(pages)))


def self_check() -> None:
    qs = read("eval_questions.csv")
    assert NEED_ALL and PURE_REF and any(numbers(q["gold_answer_short"]) for q in qs)
    for q in qs:
        text, qid, gold = q["gold_answer_short"], q["id"], q["gold_pages"]
        assert numbers(f"{text} (어떤파일7.pdf p.{10**6})") == numbers(text)  # 출처 표기의 숫자는 세지 않는다
        pages = [int(x) for x in gold.split(",") if x.strip()]
        if not pages:
            assert hit(qid, gold, [1]) == ""
            continue
        assert hit(qid, gold, pages) == 1 and hit(qid, gold, []) == 0
        assert hit(qid, gold, pages[:1]) == int(len(pages) == 1 or qid not in NEED_ALL)


def ask(brain, thread: str, q: str) -> dict:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r = brain.ask(thread, q, user="eval")
    state = brain._call(brain.graph.aget_state(brain.config(thread))).values
    query = state.get("query", "")  # 검색을 안 했으면 빈 값. 재작성했으면 마지막 검색어
    found = B.search_raw(query) if query else []
    sources = r.get("sources", [])
    labels = [B.source_of(d) for d, _ in found]
    # give_up 은 sources 를 지우므로, 남아 있을 때만 대조한다
    same = "" if not sources else int(sources == labels)
    ctx = [s.strip() for s in buf.getvalue().splitlines() if "[contextualize]" in s]
    return {**r, "query": query, "found": found, "same": same, "ctx": ctx[0] if ctx else ""}


def pages_of(r: dict) -> list:
    return [d.metadata["page"] for d, _ in r["found"]]


def top3(r: dict) -> str:
    return " | ".join(f"p{d.metadata['page']} id{d.metadata['chunk_id']} {s:.4f}" for d, s in r["found"])


def ids_in(r: dict, ids: set) -> int:
    return sum(d.metadata["chunk_id"] in ids for d, _ in r["found"])


def refused(text: str) -> int:
    return int("찾을 수 없" in text or "찾지 못" in text)


def save(name: str, rows: list) -> None:
    with open(HERE / name, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    self_check()
    qs, pairs = read("eval_questions.csv"), read("followup_pairs.csv")
    brain = B.Brain(use_mcp=False).start()
    try:
        rows = []
        for p in ("pass1", "pass2"):
            for q in qs:
                r = ask(brain, f"{p}-{q['id']}", q["question"])
                gold = numbers(q["gold_answer_short"])
                rows.append({
                    "pass": p, "id": q["id"], "type": q["type"], "question": q["question"],
                    "gold_pages": q["gold_pages"], "gold_answer_short": q["gold_answer_short"],
                    "route": r["route"], "path": " > ".join(r["path"]), "search_query": r["query"],
                    "top3_pages": ",".join(map(str, pages_of(r))), "top3_page_chunk_distance": top3(r),
                    "top3_equals_bot_sources": r["same"], "answer": r["answer"],
                    "sources": " / ".join(r.get("sources", [])), "sec": f"{r['sec']:.1f}",
                    "hit_at_3": hit(q["id"], q["gold_pages"], pages_of(r)),
                    "ref_in_top3": ids_in(r, PURE_REF), "ref_mixed26_in_top3": ids_in(r, MIXED_REF),
                    "refused": refused(r["answer"]),
                    "num_match_auto_ref_only": int(gold <= numbers(r["answer"])) if gold else "",
                })
                save("eval_results_after.csv", rows)
            print(p, "끝", flush=True)

        out = []
        for x in pairs:
            t = f"pair-{x['id']}"
            a = ask(brain, t, x["first_q"])
            r = ask(brain, t, x["second_q"])
            out.append({
                "id": x["id"], "first_q": x["first_q"], "first_answer": a["answer"], "second_q": x["second_q"],
                "contextualize": r["ctx"], "standalone": r["standalone"],
                "changed": int(r["standalone"] != x["second_q"]), "route": r["route"],
                "search_query": r["query"], "top3_pages": ",".join(map(str, pages_of(r))),
                "top3_page_chunk_distance": top3(r), "answer": r["answer"],
                "sources": " / ".join(r.get("sources", [])), "sec": f"{r['sec']:.1f}",
            })
            save("eval_pairs_results_after.csv", out)
        print("pairs 끝", flush=True)

        for i, q in (("N4", "김치 발효는 보통 몇 도에서 해요?"), ("N5", "화성 탐사 로버는 어떤 일을 해요?")):
            r = ask(brain, f"extra-{i}", q)
            print(i, r["route"], " > ".join(r["path"]), "|", r["answer"].replace("\n", " ")[:80], flush=True)
    finally:
        brain.close()


if __name__ == "__main__":
    main()
