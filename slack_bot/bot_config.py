"""✏️ 내 데이터 봇 설정 — 미니 프로젝트에서는 **이 파일 하나만** 고칩니다

   이 봇(bot_graph.py · slack_agent_bot.py)은 «무엇을 찾아 답하는 봇인가» 를 전부 여기서 읽습니다.
   기본값은 학칙 봇(10주차 학칙.pdf 전체)입니다. 내 데이터 봇으로 바꾸는 순서:

     ① 내 문서를  my_data/  폴더에 넣는다             (PDF · MD · TXT · CSV — 10주차 2교시 «형식»)
     ② python build_my_index.py                      → index_my/ 가 생긴다 (임베딩 · 저장)
     ③ 아래 «✏️» 표시 값을 내 주제로 바꾼다            (INDEX · TOPIC · 예시 질문 · 문서 이름 …)
     ④ python bot_graph.py                           → 터미널에서 먼저 확인
     ⑤ python slack_agent_bot.py                     → 슬랙에서

   ★ 10 · 12주차에 이미 만든 인덱스가 있으면 ① ② 를 건너뛰고 INDEX 에 그 폴더 경로만 적어도 됩니다.
     단, 그 인덱스를 만든 임베딩 모델과 .env 의 EMBED_MODEL 이 같아야 합니다 (다르면 차원이 달라 검색이 깨집니다).

  ⚠️ 아래 글자 안에 중괄호 { } 를 쓰지 마세요 — 프롬프트 틀(ChatPromptTemplate)이 변수로 읽습니다.
"""

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ── ✏️ ① 인덱스 — 어느 폴더의 벡터 인덱스를 읽나 (이 폴더 기준 경로) ─────────────
#    학칙 봇: "index_pdf"  (10주차 slack_bot_mode 에서 복사해 온 것)
#    내 데이터: "index_my"  (build_my_index.py 가 만든 것)  ·  12주차 인덱스: "../../../12week_new/code/…"
INDEX = os.getenv("BOT_INDEX", "index_my")
INDEX_DIR = (HERE / INDEX).resolve()

# ── ✏️ ② 무엇을 하는 봇인가 ──────────────────────────────────────────────
USE_RAG = True   # 문서에서 찾아 답하는 갈래 (② Agentic RAG)  — MCP 만 하는 팀은 False
USE_MCP = True   # 메모 도구 갈래 (③ MCP 도구 + 승인)          — RAG 만 하는 팀은 False (또는 --no-mcp)

BOT_INTRO = "문서 질의응답 봇"                # 도움말 · 사용법 첫 줄
TOPIC = "문서"                                   # 분류 갈래 이름 (짧게 — «도구» «도움말» «일반» 과 겹치면 안 됨)
TOPIC_DESC = "올려 둔 문서(논문·설명서·보고서 등)의 내용을 찾아봐야 답할 수 있는 질문 — 방법·절차·설정·수치·조건·결과·한계, 또는 문서에 어떤 내용이 나와 있는지 묻는 질문"
TOPIC_EXAMPLES = [                                # 분류 예시 2~3개 — 헷갈리는 구어체를 넣을수록 좋다 (12주차)
    "이 문서 평가 지표가 뭐야?",
    "저자들이 말한 한계가 뭐야?",
    "설치 순서도 나와 있어?",
]
DOC_NAME = "문서"                           # 프롬프트 속 «어디에서 찾나» · «…에서 찾지 못했습니다»
REWRITE_HINT = "문서에 나올 만한 용어(항목 이름·수치·절차·조건 등)"   # 재작성할 때 쓰게 할 낱말
REWRITE_EXAMPLE = "'그거 얼마나 해야 돼?' → '해당 작업의 권장 주기는 얼마인가요?'"
CITE_EXAMPLE = "파일명 p.3"                            # 답 끝에 밝힐 출처의 예 (조 번호 · 파일 이름 · 쪽 · 행 …)
TOPIC_HELP = "올려 둔 문서(논문·설명서 등)의 내용을 물으면 PDF 에서 찾아 쪽 번호와 함께 답합니다. PDF 를 채널에 올리면 그 문서로 바꿔 읽습니다"

# 터미널 데모 질문 — (스레드, 질문). 같은 스레드에서 이어 묻는 줄을 꼭 넣으세요 (① 기억 확인)
DEMO = [
    ("thread-A", "전원은 어떻게 공급해?"),
    ("thread-A", "그럼 배터리로도 돼?"),   # 같은 스레드 후속 질문 (스레드 기억 확인)
    ("thread-B", "안녕하세요!"),                             # 일반 갈래
    ("thread-B", "양자컴퓨터는 어떻게 동작해?"),
    ("thread-C", "흙 습도가 25%인데 물을 얼마나 줘야 해?"),        # 도구 갈래 — 읽기 (승인 없음)
    ("thread-D", "방금 80mL 급수했어. 기록해줘"),                 # 도구 갈래 — 쓰기 (⏸ 승인)
]


# ── 출처 한 줄 — 슬랙 답 아래 «📚 근거» 에 쓰인다 (10주차 metadata 의 회수) ───────────
def source_label(doc) -> str:
    """metadata 로 «어디서 왔나» 한 줄을 만든다.

    학칙 인덱스(10주차 build_index.py): article «제29조(제적)» · page
    내 데이터 인덱스(build_my_index.py): title(문서 제목 · CSV 첫 칸) · page(PDF 쪽) · row(CSV 행)
    """
    m = doc.metadata
    head = m.get("article") or m.get("title") or m.get("chapter") or ""
    where = m.get("source", "?")
    if "page" in m:
        where += f" p.{m['page']}"
    if "row" in m:
        where += f" 행{m['row']}"
    return f"{head} · {where}" if head else where


# ─────────────────────────────────────────────────────────────────────────
# ✏️ 예시 — 내 데이터 봇으로 바꾼 모습 (주석을 풀고 위 값 대신 쓰세요)
#
# INDEX = os.getenv("BOT_INDEX", "index_my")
# INDEX_DIR = (HERE / INDEX).resolve()
# BOT_INTRO = "동아리 안내 봇"
# TOPIC = "동아리"
# TOPIC_DESC = "우리 동아리의 회칙 · 모임 일정 · 회비 · 장비 대여 규칙을 찾아봐야 답할 수 있는 질문"
# TOPIC_EXAMPLES = ["회비 얼마야?", "카메라 빌리려면 어떻게 해?", "정기 모임 언제야?"]
# DOC_NAME = "동아리 자료"
# REWRITE_HINT = "회칙 용어(회비·정기모임·장비대여·가입·탈퇴 등)"
# REWRITE_EXAMPLE = "'돈 언제 내?' → '회비 납부 기한은 언제인가요?'"
# CITE_EXAMPLE = "회칙.md"
# TOPIC_HELP = "회칙 · 일정 · 회비 · 장비 대여를 물으면 동아리 자료에서 찾아 출처와 함께 답합니다"
# DEMO = [("thread-A", "회비는 얼마예요?"), ("thread-A", "그럼 그거 언제까지 내요?"), ("thread-B", "안녕!")]
