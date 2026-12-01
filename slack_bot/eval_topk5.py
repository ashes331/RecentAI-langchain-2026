"""TOP_K=5 시험 — 기준 코드를 고치지 않고 이 프로세스 안에서만 bot_graph.TOP_K 를 덮어쓴다.

실행 (slack_bot/ 에서):  PYTHONUTF8=1 ../venv/Scripts/python eval_topk5.py → eval_topk5_results.csv
search_raw 의 기본 인자는 정의할 때 값이 굳어서, 기록용 search_raw 도 같은 k 로 감싼다.
"""

import functools
import time

import bot_graph as B
import eval_run as E
from langchain_core.callbacks import BaseCallbackHandler

K = 5
B.TOP_K = K
B.search_raw = functools.partial(B.search_raw, k=K)


class Spy(BaseCallbackHandler):
    """LLM 에 실제로 들어간 메시지 글자 수와 ollama 가 센 입력·출력 토큰 수."""

    def __init__(self):
        self.calls = []

    def on_chat_model_start(self, serialized, messages, **kw):
        self.calls.append({"chars": sum(len(str(m.content)) for m in messages[0]), "in": 0, "out": 0})

    def on_llm_end(self, response, **kw):
        u = getattr(response.generations[0][0].message, "usage_metadata", None) or {}
        self.calls[-1].update({"in": u.get("input_tokens", 0), "out": u.get("output_tokens", 0)})


def main() -> None:
    E.self_check()
    spy = Spy()
    B.llm.callbacks = [spy]
    base = {r["id"]: r for n in ("eval_results.csv", "eval_extra_results.csv") for r in E.read(n) if r["pass"] == "pass1"}
    qs = E.read("eval_questions.csv") + E.read("eval_extra_questions.csv")
    brain = B.Brain(use_mcp=False).start()
    rows = []
    try:
        for q in qs:
            spy.calls = []
            t = time.perf_counter()
            r = E.ask(brain, f"k5-{q['id']}", q["question"])
            assert len(r["found"]) in (0, K) and r["same"] in ("", 1), (q["id"], len(r["found"]), r["same"])
            state = brain._call(brain.graph.aget_state(brain.config(f"k5-{q['id']}"))).values
            rows.append({
                "top_k": K, "id": q["id"], "type": q["type"], "question": q["question"], "gold_pages": q["gold_pages"],
                "route": r["route"], "path": " > ".join(r["path"]), "search_query": r["query"],
                "top5_pages": ",".join(map(str, E.pages_of(r))), "top5_page_chunk_distance": E.top3(r),
                "answer": r["answer"], "sources": " / ".join(r.get("sources", [])), "sec": f"{r['sec']:.1f}",
                "hit_at_5": E.hit(q["id"], q["gold_pages"], E.pages_of(r)), "refused": E.refused(r["answer"]),
                "ref_in_top5": E.ids_in(r, E.PURE_REF), "ref_mixed26_in_top5": E.ids_in(r, E.MIXED_REF),
                "changed_vs_k3_pass1": int(r["answer"] != base[q["id"]]["answer"]),
                "docs_chars": len(state.get("docs", "")), "max_prompt_chars": max((c["chars"] for c in spy.calls), default=0),
                "max_input_tokens": max((c["in"] for c in spy.calls), default=0),
                "max_in_plus_out_tokens": max((c["in"] + c["out"] for c in spy.calls), default=0),
                "llm_calls": len(spy.calls),
            })
            E.save("eval_topk5_results.csv", rows)
    finally:
        brain.close()
    print("끝", len(rows), "num_ctx(코드):", B.llm.num_ctx)


if __name__ == "__main__":
    main()
