"""추가 질문 — eval_extra_questions.csv 를 2회 실행해 eval_extra_results.csv 로 저장한다.

질문은 CSV 에만 둔다(이 파일에는 논문 내용을 적지 않는다). 부르는 방식은 eval_run.py 와 같다.
실행 (slack_bot/ 에서):  PYTHONUTF8=1 ../venv/Scripts/python eval_extra.py
"""

import bot_graph as B
import eval_run as E


def main() -> None:
    qs = E.read("eval_extra_questions.csv")
    brain = B.Brain(use_mcp=False).start()
    rows = []
    try:
        for p in ("pass1", "pass2"):
            for q in qs:
                r = E.ask(brain, f"{p}-{q['id']}", q["question"])
                rows.append({
                    "pass": p, "id": q["id"], "type": q["type"], "question": q["question"],
                    "gold_pages": q["gold_pages"], "note": q["note"],
                    "route": r["route"], "path": " > ".join(r["path"]), "search_query": r["query"],
                    "top3_pages": ",".join(map(str, E.pages_of(r))), "top3_page_chunk_distance": E.top3(r),
                    "answer_head100": r["answer"].replace("\n", " ")[:100], "answer": r["answer"],
                    "sources": " / ".join(r.get("sources", [])), "sec": f"{r['sec']:.1f}",
                    "refused": E.refused(r["answer"]),
                    "ref_in_top3": E.ids_in(r, E.PURE_REF), "ref_mixed26_in_top3": E.ids_in(r, E.MIXED_REF),
                })
                E.save("eval_extra_results.csv", rows)
    finally:
        brain.close()


if __name__ == "__main__":
    main()
