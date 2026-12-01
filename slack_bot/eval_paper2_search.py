"""논문 2 검색만 — eval_paper2_questions.csv 의 Q 행을 답 생성 없이 search_raw(k=8) 로 돌린다.

실행 (slack_bot/ 에서):  PYTHONUTF8=1 ../venv/Scripts/python eval_paper2_search.py
질문은 CSV 에서만 읽는다. 결과 파일이 이미 있으면 덮어쓰지 않고 멈춘다.
"""

import csv
import json
import time

import bot_graph as B

EXPECTED_SOURCE = "2510.10025v2.pdf"  # 다른 논문이 올라가 있으면 돌리지 않는다
K = 8
OUT = B.HERE / "eval_paper2_search_k8.csv"
OUT_CHUNKS = B.HERE / "eval_paper2_search_k8_chunks.csv"


def save(path, header: list, rows: list) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as f:  # x: 이미 있으면 덮어쓰지 않는다
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main() -> None:
    paper = B.INDEX_DIR / "paper.json"
    source = json.loads(paper.read_text(encoding="utf-8")).get("source") if paper.exists() else None
    print(f"인덱스 {B.INDEX_DIR.name}/ · paper.json source: {source}")
    if source != EXPECTED_SOURCE:
        raise SystemExit(f"멈춤: source 가 {EXPECTED_SOURCE} 가 아닙니다.")
    for p in (OUT, OUT_CHUNKS):
        if p.exists():
            raise SystemExit(f"멈춤: 결과 파일이 이미 있습니다 — {p}")
    with (B.HERE / "eval_paper2_questions.csv").open(encoding="utf-8-sig", newline="") as f:
        questions = [(r["id"], r["입력할 질문"]) for r in csv.DictReader(f) if r["id"].startswith("Q")]

    start = time.perf_counter()
    rows, chunks = [], []
    for qid, q in questions:
        hits = [(d.metadata, d.page_content, f"{s:.2f}") for d, s in B.search_raw(q, k=K)]
        assert len(hits) == K and all(m["source"] == EXPECTED_SOURCE for m, _, _ in hits), qid
        rows.append([qid, q, ",".join(str(m["page"]) for m, _, _ in hits),
                     ",".join(str(m["chunk_id"]) for m, _, _ in hits), ",".join(s for _, _, s in hits)])
        chunks += [[qid, i, m["page"], m["chunk_id"], s, " ".join(t.splitlines())]
                   for i, (m, t, s) in enumerate(hits, 1)]
    sec = time.perf_counter() - start

    save(OUT, ["id", "질문", "상위8쪽", "상위8chunk_id", "상위8거리"], rows)
    save(OUT_CHUNKS, ["id", "순위", "쪽", "chunk_id", "거리", "청크 전문"], chunks)
    print(f"\n── 요약 ──\n질문 {len(rows)}개\n소요 {sec:.1f}초\n저장: {OUT}\n저장: {OUT_CHUNKS}")


if __name__ == "__main__":
    main()
