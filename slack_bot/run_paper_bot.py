"""[확장] 문서 업로드를 붙인 실행 파일 — slack_agent_bot.py 는 한 줄도 고치지 않는다

   실행 (이 폴더에서):
       python run_paper_bot.py              # slack_agent_bot.py 와 같은 봇 + PDF 업로드로 문서 교체
       python run_paper_bot.py --no-mcp     # MCP 없이 (기준 봇과 같은 옵션)
   업로드만 끄려면 .env 에 UPLOAD_ENABLED=0  (그러면 python slack_agent_bot.py 와 똑같이 동작한다)

   어떻게 붙이나
     ① slack_agent_bot 을 «가져온다» — 가져오면 app · 이벤트 연결 · answer() 가 이미 만들어진다
        (그 파일의 `if __name__ == "__main__":` 아래 코드는 가져올 때 실행되지 않는다)
     ② paper_upload.register(app)    — 같은 app 에 `file_shared` 이벤트(PDF 올림)를 하나 더 연결한다
     ③ answer() 를 한 겹 감싼다       — 기준 on_mention() 은 호출할 때마다 모듈의 answer 를 찾아 쓰므로,
                                        여기서 바꿔 끼우면 «PDF 를 첨부한 멘션» · `현재 문서` · `기본 문서` 이 질문 처리로 가지 않는다
     ④ 기준 파일 __main__ 의 시작 순서(인덱스 확인 → Brain 시작 → 소켓 연결)를 그대로 따라 한다
"""

import sys

sys.stdout.reconfigure(encoding="utf-8")  # 가져오는 파일들이 한글을 찍기 전에 (윈도 콘솔 대비)

import slack_agent_bot as base  # noqa: E402  ← 기준 봇 (수정하지 않음)
import paper_upload  # noqa: E402

from slack_bolt.adapter.socket_mode import SocketModeHandler  # noqa: E402
from slack_sdk.errors import SlackApiError  # noqa: E402

C = base.C

# ── ② ③ 기준 봇에 붙이기 ──────────────────────────────────────────
paper_upload.register(base.app)

_base_answer = base.answer


def answer_with_upload(event: dict, client) -> None:
    if paper_upload.intercept_mention(event, client):  # 파일이 붙은 멘션 · 현재 문서 · 기본 문서
        return
    _base_answer(event, client)


base.answer = answer_with_upload  # on_mention · on_dm 이 부르는 answer 를 바꿔 끼운다


# ── ④ 시작 (기준 __main__ 과 같은 순서) ───────────────────────────
def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    print("=" * 60)
    print(f"봇         : {C.BOT_INTRO}  (갈래 {' · '.join(base.ROUTES)})  + 문서 업로드 확장")
    print(f"인덱스     : {base.INDEX_DIR}")
    print(f"모델       : {base.MODEL} (판단 · 답)  /  도구 모델 {base.TOOL_MODEL}")
    if C.USE_RAG:
        try:
            top = base.search(C.TOPIC, k=1)[0][0]
            print(f"인덱스 확인 ✅ ({base.source_of(top)})")
        except SystemExit:
            raise
        except Exception as e:
            raise SystemExit(f"인덱스 검색 실패 — {type(e).__name__}: {e}\n"
                             "  → ollama 가 켜져 있나?  EMBED_MODEL 이 인덱스를 만든 모델과 같은가?")
        if paper_upload.ENABLED:
            print(paper_upload.describe_current().replace("`", ""))

    base.brain = base.Brain(use_mcp=C.USE_MCP and "--no-mcp" not in sys.argv).start()  # answer() 가 읽는 전역 brain
    print(f"MCP 도구   : {', '.join(base.brain.tool_names) or '(끔)'}  · 승인 필요: {', '.join(sorted(base.DANGEROUS))}")
    print("슬랙에서 @내앱이름 질문 · PDF 올리기 · `@봇 현재 문서` · `@봇 기본 문서`.  끝낼 때는 Ctrl+C")
    print("=" * 60)
    try:
        SocketModeHandler(base.app, base.APP_TOKEN).start()
    except SlackApiError as e:
        raise SystemExit(f"앱 토큰으로 연결하지 못했습니다: {e.response['error']}")
    finally:
        base.brain.close()


if __name__ == "__main__":
    main()
