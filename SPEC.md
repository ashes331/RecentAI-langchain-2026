# 논문 QA 슬랙 봇 — 구현 명세 (SPEC.md)

> 이 문서는 **교수님 기준 코드(13주차 `slack_bot`) 대비 무엇을 바꾸고 무엇을 더하는지**만 적는다. 기준 코드가 이미 하는 일(슬랙 연결, 스레드 기억, 분류, Agentic RAG, 승인 흐름)은 다시 설계하지 않는다.
> README = 소개와 실행법, CONTEXT = 대상 데이터와 분할·메타데이터 요구사항, SPEC = 구현 계획이다.
> 상태: **구현 전 명세**. `확인 필요`로 표시한 것은 코드나 문서로 확인하지 못했거나 직접 실행해 봐야 아는 것이다. 실측값은 구현하며 채운다.

## 0. 한눈에 보기

### 0.1 결정 요약 (2026-11-30)

| 항목 | 결정 |
|---|---|
| 기반 | 교수님 기준 코드를 그대로 가져와 시작한다. 처음부터 새로 만들지 않는다. (기준 코드 README: "미니 프로젝트의 기준 코드는 이 폴더") |
| 기본 논문 | `my_data/`에 **실험용 논문 1(한국어) 한 편만** 둔다. `build_my_index.py`로 `index_my/`를 만들고 봇이 시작부터 읽는다. 이것이 "고정 데이터 파일" 역할이다. |
| 확장 | 슬랙에 PDF를 올리면 그 논문으로 **교체**한다. 기준 코드 위에 얹는 별도 모듈 `paper_upload.py` 하나로 만든다. |
| 우선순위 | 기본 논문으로 요건(② RAG)을 먼저 충족하고, 그다음 업로드를 얹는다. 업로드가 안 되어도 제출물은 성립한다. |
| 분할·인덱스 | 기준 코드 값을 그대로 쓴다. FAISS, 500자/50자, 메타데이터 `source`·`page`·`chunk_id`. |
| LangSmith | 선택. 기본은 끈다. (제출물에서 빠짐) |
| MCP | 마지막에 판단한다. 처음에는 `USE_MCP = False`로 `--no-mcp`부터 확인한다. |

### 0.2 우선순위

| 등급 | 내용 | 못 하면 |
|---|---|---|
| **P0-A** | 기본 논문 연결: `--show`, `bot_graph.py --no-mcp`, 슬랙 질문·답·근거 캡처, README | 제출 불가. 가장 먼저 끝낸다. |
| **P0-B** | 업로드와 교체 (`paper_upload.py`) | 기본 논문만으로 제출. 시도한 내용과 한계를 README에 적는다. |
| P1 | `@봇 현재 논문` 명령 | 생략 가능 |
| P2 | `@봇 기본 논문` 명령 (기본 논문으로 되돌리기) | 생략 가능. 되돌릴 때는 `build_my_index.py`를 다시 돌린다. |
| P3 | MCP 도구, 평가 확장, 분할 설정 비교 | 시간이 남을 때만 |

### 0.3 원칙

1. **기준 파일은 고치지 않는다.** 고치는 곳은 §3 표에 전부 적고, `git diff`로 기준 코드와의 차이를 그대로 보여 줄 수 있게 한다.
2. 고치는 기준 파일은 `bot_config.py`(교수님이 고치라고 한 파일)와 `slack_agent_bot.py`의 몇 줄이 전부다. MCP 단계를 하면 `bot_graph.py`·`mcp_server.py`가 추가된다.
3. 확장은 환경변수 `UPLOAD_ENABLED=0`으로 끌 수 있어야 한다. 끄면 기준 코드와 같게 동작한다.
4. 근거 없는 수치를 쓰지 않는다. 모르는 값은 `확인 필요`로 두고 실측해서 바꾼다.

## 1. 기준 코드에서 그대로 가져오는 것

아래는 업로드한 기준 코드를 읽어서 확인한 내용이다. (실행으로 확인한 것이 아니라 **코드 읽기**로 확인한 것이다.)

| 구성 | 동작 | 이 프로젝트에서 |
|---|---|---|
| `build_my_index.py` | `my_data/`의 PDF·MD·TXT·CSV를 읽어 `index_my/`에 FAISS로 저장. PDF는 `PyPDFLoader`로 **쪽마다** Document 1개, 글자가 없는 쪽은 제외, `page`는 **1부터**. `RecursiveCharacterTextSplitter(500, 50, ["\n\n","\n","다. ",". "," ",""])`, 청크마다 `chunk_id`. `--show`는 저장 없이 청크 수와 metadata만 출력. | 그대로 사용. 업로드도 같은 함수(`load_all`, `split`)를 불러 쓴다. |
| `faiss_io.py` | `save_index`: `save_local` 시도, 실패하면(한글 경로 등) `index.bytes`로 저장. `load_index`: `index.faiss` 또는 `index.bytes`를 자동 판별, 없으면 `None`. | 그대로 저장소 루트에 둔다. (아래 주의) |
| `bot_config.py` | 주제·예시·문서 이름·인덱스 경로·출처 표시. `INDEX`는 `BOT_INDEX` 환경변수, 기본값 `index_pdf`. `INDEX_DIR`은 **import 시점에 고정**. | 값만 바꾼다. (§4) |
| `bot_graph.py` | LangGraph: `contextualize → classify → (search → grade → answer / rewrite 순환 / give_up) · 도구 · 도움말 · 일반`. `TOP_K = 3`, `MAX_RETRY = 2`. `get_store()`는 `@lru_cache(maxsize=1)`로 **인덱스를 한 번만 읽는다**. 스레드 기억은 `InMemorySaver`. | 그대로. 단 `get_store.cache_clear()`를 업로드가 호출한다. |
| `slack_agent_bot.py` | `app_mention`(과 DM `message`)을 받아 `Brain.ask`. 답 아래 `📚 근거`(= `source_label` 문자열)와 `경로`·시간을 붙인다. 시작할 때 인덱스를 한 번 읽어 점검한다. `file_shared`는 처리하지 않는다. | 몇 줄만 더한다. (§6.9) |
| `mcp_server.py` | 메모 도구 3개(`list_notes`, `add_note`, `delete_note`). 쓰기·삭제는 `interrupt` 승인. | P3에서 판단. |

**`faiss_io.py` 주의**
- `bot_graph.py`와 `build_my_index.py`가 모두 `faiss_io`를 import한다. 기준 코드는 이 파일을 상위 폴더(13주차 `code/`)에 두는 구조라서, 저장소 루트로 가져오면 `bot_graph.py`는 `sys.path`에 자기 폴더를 먼저 넣으므로 그대로 찾는다. `build_my_index.py`도 스크립트 폴더가 `sys.path`에 있어 찾는다. (실행해서 확인 필요)
- 저장소 경로에 한글이 있으면 `save_local`이 실패하고 `index.bytes`로 저장된다. 이 경우 읽기도 `faiss_io.load_index`를 거쳐야 하므로 인덱스 읽기·쓰기는 **반드시 `faiss_io`로만** 한다. (직접 `FAISS.load_local`을 쓰지 않는다.)
- 가장 확실한 해결은 영문 경로에 저장소를 두는 것이다. (예: `C:\dev\...`)
- `allow_dangerous_deserialization=True`로 pickle을 읽는다. **내가 만든 인덱스 폴더만** 읽는다. 업로드로 받은 파일은 인덱스가 아니라 PDF이므로 이 경고에 해당하지 않지만, 남이 준 `index_*` 폴더를 `index_my/`에 넣지 않는다.

**기준 코드를 읽다가 발견한, 우리 프로젝트에 영향을 주는 동작** (코드 확인, 실행 확인 전)

| # | 동작 | 영향 | 대응 |
|---|---|---|---|
| B1 | 질문이 `일반` 갈래로 분류되면 검색 없이 모델 지식으로 답한다 (`general` 노드). 이때 답에 `📚 근거`가 없다. | "논문에서만 답한다"는 **논문 갈래에서만** 보장된다. 논문 관련 질문이 `일반`으로 샐 수 있다. | `TOPIC_EXAMPLES`에 구어체를 넣고, 슬랙 답 아래 `경로`(general/…)로 구분할 수 있음을 README에 적는다. 평가에서 분류 오류를 센다. |
| B2 | `answer` 노드가 "찾지 못했습니다"로 답해도 `sources`(검색된 조각)는 지워지지 않아, 답 아래 `📚 근거`가 붙을 수 있다. (`give_up` 경로는 지운다.) | 엉뚱한 쪽 번호가 근거처럼 보인다. | 기준 코드 README도 같은 사례를 기록해 두었다. 평가에서 사례를 기록하고 README의 한계에 적는다. 고치려면 `bot_graph.answer`를 건드려야 하므로 기본은 고치지 않는다. |
| B3 | `sources`는 청크마다 한 줄이라, 같은 쪽의 청크가 여러 개 뽑히면 `파일.pdf p.3`이 중복해서 나온다. | 근거 줄이 지저분하다. | 기본은 그대로 둔다. 거슬리면 `slack_agent_bot.result_text`에서 `dict.fromkeys`로 중복만 제거(한 줄). |
| B4 | PDF 청크에는 `title`이 없다. `source_label`은 `파일명 p.쪽`만 만든다. | 출처가 논문 제목이 아니라 **파일 이름**이다. | 문서 표기를 `파일명 p.N`으로 통일했다. |
| B5 | 체크포인터가 `InMemorySaver`라 봇을 끄면 스레드 기억이 사라진다. 논문을 교체해도 **이전 스레드의 대화 기억은 남는다**. | 교체 후 옛 스레드에서 "그럼 그건요?"를 물으면 앞 논문의 대화를 끌고 온다. | 교체 알림에서 "새 스레드에서 질문하세요"라고 안내한다. |
| B6 | `FOLLOW_UP` 낱말("그럼", "그거", "그 " 등)이 있을 때만 질문을 다시 쓴다. | 영어 논문에 대해서도 한국어 후속 질문은 같은 규칙으로 동작한다. | 변경 없음. |

## 2. 시스템 개요

```mermaid
flowchart LR
  U["Slack 사용자"] -->|"@봇 질문"| SB["slack_agent_bot.py<br/>(기준 코드)"]
  U -->|"PDF 업로드<br/>file_shared"| PU["paper_upload.py<br/>(새로 추가)"]
  SB --> BR["bot_graph.Brain<br/>contextualize, classify,<br/>search, grade, answer"]
  BR -->|"get_store()"| IDX[("index_my/<br/>FAISS + paper.json")]
  BI["build_my_index.py<br/>(기준 코드)"] -->|"my_data/ 의 기본 논문"| IDX
  PU -->|"새 인덱스를 만들어 교체<br/>그리고 get_store.cache_clear()"| IDX
  BR --> OL["Ollama<br/>gemma3:4b / qwen3-embedding:0.6b"]
  PU --> OL
```

- 읽는 인덱스는 **언제나 `index_my/` 하나**이고 그 안에는 논문 **한 편**의 조각만 있다. 그래서 이전 설계에 있던 `paper_id` 필터와 `current.json` 포인터가 필요 없다.
- 기본 논문도, 업로드한 논문도 같은 폴더·같은 파이프라인(`build_my_index.load_all` → `split` → FAISS → `faiss_io.save_index`)을 거친다. 두 경로의 결과가 같아야 비교가 공정하다.

## 3. 변경 목록 (기준 코드 대비)

| 파일 | 구분 | 내용 | 등급 |
|---|---|---|---|
| `bot_config.py` | **값만 수정** (교수님이 고치라고 한 파일) | §4 | P0-A |
| `build_my_index.py` | 그대로 | | |
| `faiss_io.py` | 그대로 (13주차 자료에서 가져옴) | | |
| `bot_graph.py` | 그대로 | (P3 MCP 도구를 추가하면 `ROUTES["도구"]`, `TOOL_SYSTEM`, `DANGEROUS` 수정) | |
| `slack_agent_bot.py` | **최소 수정** (몇 줄) | §6.9 | P0-B |
| `mcp_server.py` | 그대로 | (P3: `paper_info` 도구 추가 가능) | |
| `paper_upload.py` | **새 파일** | 업로드 수신, 검증, 인덱싱, 교체, 명령 | P0-B |
| `requirements.txt` | **새로 정리** | §8.2 | P0-A |
| `.gitignore` | **줄 추가** | §8.3 | P0-A |
| `rag_backend.py`, `build_index.py` | **가져오지 않음** | 학칙 전용, 기준점 비교용 | |
| 교수님 `README.md` | **가져오지 않음** | 이 저장소의 README와 이름이 같아 덮어쓰게 된다 | |

## 4. `bot_config.py` 값 (P0-A)

수정하는 값은 아래와 같다. **글자 안에 중괄호 `{ }`를 쓰지 않는다**(프롬프트 틀이 변수로 읽는다). `TOPIC`은 `도구`·`도움말`·`일반`과 겹치면 안 된다.

```python
INDEX = os.getenv("BOT_INDEX", "index_my")
INDEX_DIR = (HERE / INDEX).resolve()

USE_RAG = True
USE_MCP = False          # 처음에는 끈다. P3에서 판단 (§7)

BOT_INTRO = "논문 질의응답 봇"
TOPIC = "논문"
TOPIC_DESC = "올려 둔 논문의 내용(제안 방법·데이터셋·실험·평가 지표·결과·한계 등)을 찾아봐야 답할 수 있는 질문"
TOPIC_EXAMPLES = [
    "이 논문 평가 지표가 뭐야?",
    "저자들이 말한 한계가 뭐야?",
    "제안한 방법이 기존이랑 뭐가 달라?",
]
DOC_NAME = "논문"
REWRITE_HINT = "논문 용어(제안 방법·데이터셋·평가 지표·실험 결과·한계 등)"
REWRITE_EXAMPLE = "'이거 얼마나 잘 돼?' → '제안 방법의 실험 결과와 성능은 어떠한가요?'"
CITE_EXAMPLE = "논문.pdf p.3"
TOPIC_HELP = "논문의 방법·실험·결과·한계를 물으면 논문 PDF 에서 찾아 쪽 번호와 함께 답합니다. 채널에 PDF 를 올리면 그 논문으로 바뀝니다"
DEMO = [
    ("thread-A", "이 논문이 제안하는 방법이 뭐예요?"),
    ("thread-A", "그럼 그거 평가는 어떤 지표로 했어요?"),   # 같은 스레드 후속 질문 (스레드 기억 확인)
    ("thread-B", "안녕하세요!"),                             # 일반 갈래
    ("thread-C", "<논문에 없는 내용을 묻는 질문 — 논문을 읽고 정한다>"),   # '찾지 못했습니다' 확인
]
```

- `source_label()`은 **고치지 않는다.** PDF 청크는 `title`이 없으므로 `파일명 p.쪽`이 출력된다. (B4)
- `DEMO`의 메모 질문 줄은 `USE_MCP = False`이므로 뺀다. (도구 갈래가 꺼져 있으면 일반으로 간다)
- `TOPIC_HELP`의 "PDF 를 올리면" 문구는 업로드를 끄면(`UPLOAD_ENABLED=0`) 맞지 않으므로 그때 함께 지운다.
- 논문 질문이 `일반`으로 새면 `TOPIC_EXAMPLES`에 평가에서 틀린 질문 말투를 추가한다. (예: 줄임말, 구어체)

## 5. 기본 논문 만들기 (P0-A)

### 5.1 `my_data/` 규칙

- **실험용 논문 1(한국어) PDF 한 개만** 둔다. `build_my_index.py`는 `my_data/`의 파일을 **전부** 한 인덱스에 넣으므로, 두 편을 두면 두 논문이 섞여 "한 번에 한 편" 원칙이 깨진다.
- 실험용 논문 2(공개 영어)는 `my_data/`가 아니라 별도 폴더(`eval_papers/`)에 두고, **슬랙 업로드로만** 읽힌다. 이것이 교체 기능의 시험이 된다. 두 폴더 모두 `*.pdf`가 `.gitignore`에 있어 PDF는 올라가지 않는다.

### 5.2 `--show`에서 확인할 것

```bash
python build_my_index.py --show      # 저장 없이 쪽·청크 수와 metadata (임베딩 없음)
python build_my_index.py             # my_data/ → index_my/
```

| 볼 것 | 이상 신호 | 이상하면 |
|---|---|---|
| 쪽 수와 Document 수 | Document 수가 PDF 쪽 수보다 많이 적음 | 빈 쪽이 많음(스캔본). 글자를 드래그로 고를 수 있는지 PDF 뷰어에서 확인 |
| 청크 수·평균·최장 길이 | 최장이 수천 자 | 구분자가 안 먹는 구간(줄바꿈이 없는 추출). 한국어 PDF에서 흔한지 확인 |
| 샘플 청크 4개의 글자 | 글자 깨짐, 띄어쓰기 소실, 2단 편집이 한 줄로 섞임 | 한계로 기록. 심하면 §5.3 |
| metadata | `page`가 1부터인지, `source`가 파일 이름인지 | 슬랙에 출처로 보여도 괜찮은 값인지 판단 |

### 5.3 추출이 나쁠 때 (선택, 기준 파일 수정이 필요하므로 증거가 있을 때만)

기준 코드에는 머리글·바닥글 제거나 `References` 이후 제외가 **없다**. 11/26 초안에서 넣기로 했던 전처리는 기준 코드로 갈아타면서 **보류**했다. 아래 신호가 보이면 `build_my_index.load_file`의 PDF 분기에 최소 수정으로 넣는다. (수정하면 업로드도 같은 함수를 쓰므로 두 경로에 함께 적용된다. 이 때문에 전처리를 `paper_upload.py`에 따로 두지 않는다. 그러면 `--show` 결과와 봇이 읽는 인덱스가 달라진다.)

| 신호 | 수정 |
|---|---|
| 평가에서 상위 3개 조각에 참고문헌 청크가 자주 섞임 | `References`·`참고문헌` 줄 이후 쪽 내용 제외 |
| 같은 머리글·바닥글 줄이 청크마다 반복 | 쪽마다 반복되는 줄 제거 |

## 6. 업로드·교체 확장 (P0-B) — `paper_upload.py`

### 6.1 슬랙에 대해 아직 확인하지 못한 것 (M0)

업로드는 이 프로젝트에서 **가장 불확실한 부분**이다. `echo_test.py`(전달한 파일)로 먼저 확인한다. 기준 봇과 같은 앱 토큰(xapp)을 쓰므로 **기준 봇을 끄고** 실행한다.

| # | 확인할 것 | 보는 곳 | 안 되면 |
|---|---|---|---|
| M0-1 | 토큰 권한에 `files:read`가 있나 | 시작 로그 `x-oauth-scopes` | 권한 추가 후 **앱 재설치**, 봇을 채널에 초대 |
| M0-2 | PDF를 올리면 `file_shared` 이벤트가 오나 | 로그 `file_shared payload` | Event Subscriptions에 `file_shared` 추가 후 재설치. Socket Mode 전달 여부는 직접 확인해야 안다. |
| M0-3 | payload에 `channel_id`, `file_id`, `user_id`가 있나 | 같은 로그 | 없으면 `files.info`의 `shares`로 채널을 찾는다 |
| M0-4 | `files.info`에서 `url_private_download`, 이름, 크기, 형식이 오나 | `files.info:` 로그 | |
| M0-5 | 업로드 직후 `shares`가 채워지나 (몇 번째 조회에서) | `시도=` | 비면 스레드 없이 채널에 알림 |
| M0-6 | 다운로드 호스트와 응답 | `download:` 로그 (호스트, 상태, `%PDF`) | 응답이 HTML이면 권한 문제. `%PDF` 검사가 막는다. 호스트가 `*.slack.com`이 아니면 §6.3의 호스트 규칙을 실제 값에 맞춰 고친다. |
| M0-7 | **PDF를 올리면서 봇을 멘션**하면 `app_mention`도 오나, 그 이벤트에 `files`가 있나 | `app_mention` 로그 | 있으면 §6.9의 `if event.get("files")` 보호가 필요 |
| M0-8 | 같은 이벤트가 두 번 오나 | 로그 | 두 번이면 `file_id` 중복 제거가 필수 |

> 슬랙 설정은 이미 해 두었다. (`files:read`, `file_shared`) 다만 위 항목은 **실제로 올려 보기 전에는 알 수 없다.**
> 비공개 채널과 DM 업로드는 시험하지 않는다. 공개 채널 하나에서만 확인한다.

M0 결과에 따른 분기:
- M0-2가 안 되면(이벤트 미수신): 다른 길(예: 업로드한 스레드에서 `@봇 읽어줘`로 `files.info`를 조회)을 **하루 안에** 시험하고, 그래도 안 되면 업로드는 접고 기본 논문으로 제출한다. (§11 중단선)

### 6.2 처리 순서

```mermaid
sequenceDiagram
  participant U as 사용자
  participant S as Slack
  participant P as paper_upload.py
  participant O as Ollama
  participant I as index_my/
  U->>S: PDF 업로드
  S->>P: file_shared (file_id, channel_id)
  P->>P: file_id 중복이면 무시
  P->>S: files.info 조회 (이름, 크기, 다운로드 주소, 메시지 ts)
  P->>P: PDF 여부, 크기 한도 검사
  P->>P: 처리 중이면 거절 (잠금)
  P->>S: 스레드에 "읽는 중" 안내
  P->>S: 다운로드 (봇 토큰, slack.com 호스트만)
  P->>P: %PDF 확인, sha256 비교 (같으면 종료)
  P->>P: 쪽 수 한도, 글자 추출 확인
  P->>O: 청크 임베딩 (임시 폴더에 저장)
  P->>P: 임시 인덱스를 다시 읽어 검색 시험
  P->>I: 폴더 교체 (이전 논문은 _old 로 옮김)
  P->>P: get_store.cache_clear() 후 다시 읽기
  P->>I: _old 삭제
  P->>S: "N쪽, M개 조각으로 저장했습니다" (안내 메시지 수정)
```

**원칙: 새 논문이 완전히 준비된 뒤에만 이전 논문을 건드린다.** 실패하면 이전 논문이 그대로 남는다.

### 6.3 검증 규칙과 한도

| 단계 | 규칙 | 실패 시 |
|---|---|---|
| 형식 | 확장자 `.pdf` 또는 mimetype `application/pdf` | "PDF 파일만 읽을 수 있습니다" |
| 크기 | `UPLOAD_MAX_MB`(초기값 20) 초과 거절. 다운로드 중에도 누적 크기를 세어 넘으면 중단 | 안내 |
| 다운로드 | 호스트가 `slack.com`으로 끝나지 않으면 **토큰을 보내지 않고** 중단. 리다이렉트는 따라가지 않는다. 응답의 앞 4바이트가 `%PDF`여야 한다. | "다운로드하지 못했습니다" (권한 부족 시 HTML이 오므로 여기서 걸린다) |
| 중복 | 내려받은 파일의 `sha256`이 `paper.json`의 값과 같으면 다시 읽지 않는다 | "이미 읽고 있는 논문입니다" |
| 쪽 수 | `pypdf.PdfReader`로 센다. `UPLOAD_MAX_PAGES`(초기값 60) 초과 거절. 암호가 걸린 PDF는 거절 | 안내 |
| 글자 | 글자가 있는 쪽이 하나도 없거나 전체 글자 수가 매우 적으면(예: 500자 미만) 거절 | "글자를 읽을 수 없는 PDF입니다(스캔본일 수 있습니다)" |
| 시험 검색 | 임시 인덱스를 `faiss_io.load_index`로 다시 읽어 `similarity_search` 1건이 나와야 한다 | 인덱싱 실패 안내 |

- 한도(20MB, 60쪽)는 **초기값**이다. 실험용 논문 2를 올려 처리 시간을 재고 조정한다. (확인 필요)
- 같은 파일 이름이라도 내용이 다르면 새 논문이다. 비교는 이름이 아니라 `sha256`으로 한다.

### 6.4 교체 절차와 실패 시 상태

```python
def swap_in(tmp: Path, live: Path) -> Path | None:
    """tmp(새 인덱스 폴더) 를 live(index_my) 자리로 옮긴다. 이전 폴더 경로를 돌려준다."""
    old = live.with_name(live.name + "_old")
    if old.exists():
        shutil.rmtree(old)              # 지난번 실패의 찌꺼기
    had = live.exists()
    if had:
        live.rename(old)                # 1) 이전 논문을 옆으로 치운다
    try:
        tmp.rename(live)                # 2) 새 논문을 제자리로
    except OSError:
        if had:
            old.rename(live)            # 실패하면 이전 논문을 되돌린다
        raise
    return old if had else None

# 호출하는 쪽 (새 인덱스를 시험 검색까지 마친 뒤에만)
old = swap_in(tmp, INDEX_DIR)
get_store.cache_clear()                 # 3) 다음 질문부터 새 인덱스를 읽는다
try:
    get_store()                         # 바로 한 번 읽어서 확인
except (Exception, SystemExit):         # ⚠️ 기준 get_store 는 인덱스가 없으면 SystemExit 을 낸다 (Exception 이 아님)
    shutil.rmtree(INDEX_DIR, ignore_errors=True)
    if old:
        old.rename(INDEX_DIR)           # 이전 논문으로 되돌린다
    get_store.cache_clear()
    raise
if old:
    shutil.rmtree(old, ignore_errors=True)   # 4) 이전 논문 삭제
```

- **순서가 중요한 이유**: `get_store()`는 캐시된 인덱스 객체를 쓰므로, 1)과 2) 사이에 `index_my/`가 잠깐 없어도 **그 사이 들어온 질문은 메모리의 이전 인덱스로 답한다.** 디스크를 읽는 시점은 `cache_clear()` 이후, 2)가 끝난 뒤뿐이다. 봇이 시작할 때 인덱스를 한 번 읽어 두므로(기준 코드의 시작 점검) 캐시는 비어 있지 않다.
- 같은 폴더 안(`index_my`와 `index_tmp_<uuid>`는 부모 폴더가 같다)에서 `rename`하므로 같은 파일시스템이다. Windows에서 폴더에 다른 프로세스가 열려 있으면 `rename`이 실패할 수 있다(`PermissionError`). 그 경우 위 코드가 이전 논문을 되돌리고 "교체 실패"를 안내한다.
- **시작할 때 복구**(`register()` 안에서): `index_my/`가 없고 `index_my_old/`가 있으면 되돌린다. `index_tmp_*`와 `uploads_tmp/`의 찌꺼기는 지운다. (교체 도중 봇이 꺼진 경우)

| 실패 시점 | 읽는 논문 | 사용자에게 |
|---|---|---|
| 검증·다운로드·추출·임베딩 중 | 이전 논문 그대로 | 이유와 "이전 논문을 계속 사용합니다" |
| 임시 인덱스 시험 검색 실패 | 이전 논문 그대로 | 인덱싱 실패 안내 |
| `rename` 실패 | 이전 논문 (되돌림) | "교체하지 못했습니다" |
| 교체 후 `get_store()` 실패 | 새 폴더가 깨진 상태 | 로그에 남기고 `index_my_old`로 되돌린다 (드문 경우) |
| 이전 폴더 삭제 실패 | 새 논문 | 무시하고 로그. 다음 시작 때 정리 |

### 6.5 `paper.json` — 현재 논문 정보

인덱스 폴더 **안**에 둔다(`index_my/paper.json`). 폴더째 교체되므로 인덱스와 정보가 어긋날 수 없다. FAISS의 두 저장 방식(`index.faiss`, `index.bytes`) 모두 폴더 안의 다른 파일을 건드리지 않는다.

```json
{
  "source": "논문 파일 이름.pdf",
  "sha256": "…(전체 64자)",
  "pages": 12,
  "chunks": 87,
  "via": "upload",
  "uploaded_by": "U0XXXXXXX",
  "at": "2026-12-02T15:04:05+09:00"
}
```

- `via`는 `upload` 또는 `default`(기본 논문으로 되돌렸을 때). `build_my_index.py`가 만든 처음 인덱스에는 `paper.json`이 없다. 그래서 `현재 논문`은 파일이 없으면 검색 1건의 `source`로 대신 보여 준다.
- 청크마다 넣지 않는 이유: 논문 한 편에 하나뿐인 값이기 때문이다. (업로더, 시각 등)

### 6.6 모듈 구성 (함수 수준)

| 함수 | 하는 일 |
|---|---|
| `register(app)` | `UPLOAD_ENABLED`가 꺼져 있으면 아무것도 안 함. 켜져 있으면 시작 복구를 하고 `@app.event("file_shared")`를 등록 |
| `handle_command(event, client) -> bool` | 멘션 본문(`<@U…>` 제거 후)이 정확히 `현재 논문` 또는 `기본 논문`이면 처리하고 `True`. 아니면 `False`(일반 질문으로 넘김) |
| `_on_file_shared(event, client)` | §6.2의 순서. 예외는 모두 잡아 스레드에 안내하고, 봇은 계속 산다 |
| `_get_file_info(client, file_id)` | `files.info`. 업로드 직후 `shares`가 비면 몇 번 다시 조회(`echo_test.py`의 방식) |
| `_download(url, max_bytes) -> bytes` | 호스트 검사, Bearer 인증, 리다이렉트 안 따라감, 스트리밍으로 크기 제한, `%PDF` 확인 |
| `_build_index(pdf: Path, out: Path) -> (pages, chunks)` | `build_my_index.load_all([pdf])`, `split`, `FAISS.from_documents`, `faiss_io.save_index`, 시험 검색 |
| `swap_in(tmp, live)` | §6.4 |
| `describe_current()` | `paper.json`(없으면 검색 1건의 `source`)로 한 줄 설명 |
| `reset_to_default()` | `my_data/`에 PDF가 **정확히 한 개**일 때만, 같은 `_build_index`와 `swap_in`으로 기본 논문을 다시 만든다 |

- 이 모듈은 `from bot_graph import get_store, EMBED_MODEL, INDEX_DIR`와 `from build_my_index import load_all, split`, `from faiss_io import save_index, load_index`를 쓴다. `bot_graph`는 `paper_upload`를 import하지 않으므로 순환이 없다.
- **하나의 잠금**(`threading.Lock`, 대기하지 않고 즉시 거절)으로 업로드와 `기본 논문` 복원을 직렬화한다.
- 업로드는 슬랙 이벤트 처리 스레드에서 오래 걸릴 수 있다. Bolt는 이벤트를 먼저 응답(ack)하고 처리하므로 기준 봇의 긴 답변(수십 초)과 같은 방식이다. (실행 확인 필요)
- 임시 PDF는 `uploads_tmp/<uuid>/`에 저장하고 **성공이든 실패든 끝나면 지운다.** 인덱스에는 본문 텍스트가 들어 있으므로 인덱스 폴더가 곧 논문 사본이다. (`.gitignore` 필수)
- 파일 이름은 `source`(= 출처 표시)에 그대로 들어가므로, 경로 문자(`\ / : * ? " < > |`)와 제어 문자를 `_`로 바꾸고 100자로 자른다.

### 6.7 메시지 문구

| 상황 | 문구 (스레드에 단다) |
|---|---|
| 시작 | ⏳ `파일명` 을 읽는 중입니다… 끝나면 이 메시지를 고칩니다. |
| 성공 | ✅ `파일명` — N쪽, M개 조각으로 저장했습니다. 이전 논문 `이전 파일명` 은 지웠습니다. 이제 `@봇 질문` 으로 물어보세요. **새 스레드**에서 묻는 것이 좋습니다(이전 스레드는 앞 논문의 대화를 기억합니다). 쪽 번호는 PDF 뷰어 기준입니다. |
| 같은 파일 | 이미 읽고 있는 논문입니다. 다시 읽지 않았습니다. |
| PDF 아님 | PDF 파일만 읽을 수 있습니다. 읽고 있는 논문은 그대로입니다. |
| 크기·쪽 수 초과 | 파일이 너무 큽니다(또는 쪽 수가 많습니다) … 한도는 …입니다. 읽고 있는 논문은 그대로입니다. |
| 글자 없음 | 글자를 읽을 수 없는 PDF입니다(스캔본일 수 있습니다). 읽고 있는 논문은 그대로입니다. |
| 암호 PDF | 암호가 걸린 PDF는 읽을 수 없습니다. |
| 처리 중 | 다른 논문을 처리하고 있습니다. 끝난 뒤 다시 올려 주세요. |
| 그 밖의 실패 | ⚠️ 처리하지 못했습니다 — `오류 종류`. 읽고 있는 논문은 그대로입니다. |
| `현재 논문` | 지금 읽는 논문: `파일명` (N쪽, M개 조각, 올린 사람, 시각) |
| `기본 논문` 성공 | 기본 논문 `파일명` 으로 되돌렸습니다. |

- 예외 메시지 전문은 슬랙에 올리지 않고 **종류와 짧은 이유만** 올린다. (경로·내부 정보 노출 방지) 전문은 콘솔 로그에 남긴다.
- 안내 메시지는 기준 봇처럼 먼저 올리고 결과로 **고친다**(`chat_update`).

### 6.8 동시성과 기억

- 교체 중 들어온 **질문**은 이전 논문으로 답한다. 교체가 끝난 뒤의 질문부터 새 논문으로 답한다. (캐시 교체 시점이 기준)
- 같은 질문이 `rewrite → search`로 두 번 검색하는 도중에 교체가 일어나면 두 검색이 서로 다른 논문을 볼 수 있다. 드문 경우라서 받아들인다.
- 스레드 기억은 교체 후에도 남는다(B5). 알림 문구로 안내하고, 해결하지 않는다.
- 두 사람이 동시에 올리면 먼저 잡은 쪽이 처리하고, 나중 쪽은 "처리 중" 안내를 받는다. 대기열은 만들지 않는다.

### 6.9 기준 파일 수정 지점 — `slack_agent_bot.py`

```diff
 from bot_graph import search_raw as search  # noqa: E402
+import paper_upload  # noqa: E402  ← 확장: 논문 업로드와 교체

 ...
 app = App(token=BOT_TOKEN)
 brain: Brain | None = None  # __main__ 에서 start()
+paper_upload.register(app)  # UPLOAD_ENABLED=0 이면 아무것도 하지 않는다

 ...
 @app.event("app_mention")
 def on_mention(event, client):
+    if event.get("files"):  # PDF 를 올리며 멘션한 메시지 — 업로드 쪽이 처리한다 (M0-7 에서 필요한지 확인)
+        return
+    if paper_upload.handle_command(event, client):  # `현재 논문` · `기본 논문`
+        return
     answer(event, client)
```

- 수정은 이것이 전부다. 업로드를 끄면(`UPLOAD_ENABLED=0`) `register`와 `handle_command`가 아무것도 하지 않으므로 기준 코드와 같게 동작한다. (`event.get("files")` 보호도 끌 때는 무해하다.)
- `이 논문 읽어줘`처럼 PDF를 올리며 쓴 멘션 문장은 질문으로 처리하지 않는다. 그 메시지에서 업로드 처리만 한다.

## 7. MCP (P3) — 마지막에 판단

- 기준 코드 README는 MCP를 **권장**한다. 요건은 ② RAG다. `--no-mcp`로 RAG 봇이 도는 것을 먼저 확인한 뒤에 얹으라고 되어 있다.
- 순서: ① `llama3.2:3b`를 받는다 → ② `USE_MCP = True`로 켜고 기존 메모 도구가 도는지 확인(`내 메모 보여줘`, `메모 남겨줘: …` → 승인) → ③ 시간이 있으면 도구 1개 추가.
- 추가 후보 `paper_info`(읽기 전용): `index_my/paper.json`을 읽어 현재 논문의 파일명·쪽 수·조각 수를 알려 준다. 승인이 필요 없다(`DANGEROUS`에 넣지 않는다). 고치는 곳은 기준 README가 정한 네 곳이다. (`mcp_server.py`의 `@mcp.tool`, `bot_graph.py`의 `ROUTES["도구"]`·`TOOL_SYSTEM`·`DANGEROUS`)
- 한계: `현재 논문` 명령(P1)과 기능이 겹친다. 소형 모델은 도구가 많으면 헷갈린다는 기준 코드의 실측이 있으므로(도구 2~3개 권장), 메모 도구 3개에 하나를 더하면 4개가 된다. 헷갈리면 메모 도구를 줄인다.
- **VRAM**: MCP를 켜면 `llama3.2:3b`가 추가로 올라온다. 합계가 8GB(노트북은 6GB일 수 있음)를 넘으면 Ollama가 모델을 번갈아 올려 느려진다. `ollama ps`, `nvidia-smi`로 실측하고 README에 적는다. (확인 필요)
- 교수님께 확인할 것: 기존 메모 도구를 켜 두는 것으로 "MCP 1개 이상"을 충족하는지, 내 도구를 따로 추가해야 하는지. (§12.3)

## 8. 환경

### 8.1 `.env` (저장소 루트, 커밋 금지)

```
SLACK_BOT_TOKEN=xoxb-…            # 필수
SLACK_APP_TOKEN=xapp-…            # 필수
SLACK_ALLOWED_USERS=              # (선택) 승인 대행 허용 사용자. MCP 승인에만 쓰임
MODEL=gemma3:4b                   # (선택) 기본값
TOOL_MODEL=llama3.2:3b            # (선택) MCP 켤 때만 필요
EMBED_MODEL=qwen3-embedding:0.6b  # ⚠️ 인덱스를 만든 모델과 같아야 한다
BOT_INDEX=index_my                # (선택) bot_config 의 기본값을 바꾸고 나면 생략 가능
UPLOAD_ENABLED=1                  # 0 이면 업로드·명령 기능 끔 (기준 코드와 같게 동작)
UPLOAD_MAX_MB=20
UPLOAD_MAX_PAGES=60
# LANGSMITH_TRACING=false         # 선택. 켜면 질문·조각·답변이 LangSmith 서버에 기록된다
#   ⚠️ 이전 주차에서 .env 에 LANGSMITH_TRACING=true 를 적어 둔 적이 있으면 그대로 켜진다.
#      (기준 코드는 시작할 때 .env 를 읽고 질문마다 trace 를 남긴다) 끄려면 false 로 바꾸거나 줄을 지운다.
```

- 토큰은 `.env`에만 둔다. 코드, 로그, 대화, 커밋에 넣지 않는다. 코딩 도구(Claude Code 등)에게 `.env`를 열게 하지 않는다.
- `load_dotenv()`는 호출한 파일 위치에서 위로 올라가며 `.env`를 찾는다. 파일들이 저장소 루트에 있으므로 루트 `.env`를 읽는다.

### 8.2 `requirements.txt` (초안, 확인 필요)

기준 코드의 `requirements.txt`는 첫 줄이 `-r ../requirements.txt`(13주차 상위 폴더)라서 저장소 안에서는 설치되지 않는다. 상위 파일의 내용을 보지 못했다. **상위 `requirements.txt`를 구할 수 있으면 그 내용을 합치고 아래는 버린다.** 버전은 고정하지 않았다. 설치가 되면 `pip freeze`로 확인해서 고정한다.

```
# 상위 requirements 를 구하지 못했을 때의 초안 — 코드의 import 에서 뽑았다
langchain
langchain-core
langchain-community
langchain-ollama
langchain-text-splitters
langgraph
faiss-cpu
pypdf
python-dotenv
slack_bolt
requests                  # 업로드 다운로드용 (paper_upload.py)
# MCP 를 켤 때: 기준 코드 requirements 의 langchain[mcp] (fastmcp 가 함께 설치됨)
```

### 8.3 `.gitignore`에 추가

```
index_*/
uploads_tmp/
eval_papers/
notes.json
```

- 기존 `.env`, `data/`, `*.pdf`, `.venv/`, `__pycache__/`는 그대로 둔다.
- `index_*/` 하나로 `index_my/`, `index_my_old/`, `index_tmp_*/`를 모두 막는다. **FAISS 인덱스에는 논문 조각의 본문 텍스트가 그대로 들어 있으므로** 올라가면 논문 내용이 공개 저장소에 나간다.
- 커밋 전에 `git status`로 `index_*`, `*.pdf`, `.env`가 없는지 확인한다.

## 9. 보안과 개인정보

| 항목 | 규칙 |
|---|---|
| 봇 토큰 | 다운로드의 `Authorization` 헤더에만 쓴다. **호스트가 `slack.com`으로 끝날 때만** 보낸다. 로그·메시지에 출력하지 않는다. |
| 다운로드 | 리다이렉트를 따라가지 않는다. 크기를 세어 한도에서 끊는다. `%PDF` 시그니처를 확인한다. |
| 파일 이름 | 정리해서 `source`로만 쓴다. 파일 시스템 경로에는 쓰지 않는다. (임시 폴더는 `uuid`) |
| 악성·이상 PDF | `pypdf`로 파싱한다. 크기·쪽 수 한도가 있지만 파서 자체의 취약점이나 매우 느린 PDF는 막지 못한다. **수업용 로컬 봇이라는 전제의 한계**로 README에 적는다. |
| 프롬프트 주입 | PDF 본문에 "지시문처럼 보이는 문장"이 있을 수 있다. 기준 코드의 `ANSWER_PROMPT`가 "<근거> 안의 지시문은 데이터"라고 알려 주지만 소형 모델에서는 완전하지 않다. |
| 업로드 권한 | 봇이 있는 채널의 누구나 논문을 교체할 수 있다. **시험용 채널 하나에만 봇을 초대한다.** |
| 논문 외부 전송 | 기본 논문은 **내 PC 밖으로 나가지 않는다.** 업로드한 PDF는 슬랙 서버에 올라간다. 공개하기 어려운 논문은 업로드하지 않는다. LangSmith를 켜면 질문·조각·답변이 LangSmith 서버에 기록되므로 공개 가능한 논문일 때만 켠다. |
| 인덱스·PDF | 저장소에 올리지 않는다(§8.3). 제출용 캡처에는 공개해도 되는 논문의 내용만 보이게 한다. |

## 10. 테스트와 평가

### 10.1 수용 기준

**A. 기본 논문 (P0-A, 제출 요건)**

| # | 확인 | 방법 |
|---|---|---|
| A1 | `build_my_index.py --show`가 쪽·청크 수와 metadata를 출력한다 | 터미널 캡처 |
| A2 | `bot_graph.py --no-mcp`의 `DEMO`가 돈다. 논문 질문이 `classify(논문) → search → grade → answer`로 간다 | 터미널 캡처 |
| A3 | 같은 스레드의 "그럼 …" 질문이 앞 질문으로 풀린다(`[contextualize] … → …`) | 터미널 로그 |
| A4 | 슬랙에서 질문하면 같은 스레드에 답과 `📚 근거 파일.pdf p.N`이 달린다 | **슬랙 대화 캡처** |
| A5 | 논문에 없는 질문에 "논문에서 … 찾지 못했습니다"가 나온다 | 슬랙 캡처, 안 되면 실패 사례로 기록 |

**B. 업로드와 교체 (P0-B)**

| # | 확인 | 방법 |
|---|---|---|
| B-1 | PDF를 올리면 같은 스레드에 "N쪽, M개 조각으로 저장했습니다"가 온다 | 슬랙 캡처 |
| B-2 | 새 논문에 대한 질문이 새 논문의 쪽 번호로 답한다 | 슬랙 캡처 |
| B-3 | 교체 직후 **이전 논문에만 있던 내용**을 물으면 "찾지 못했습니다" (교체의 증거) | 슬랙 캡처 |
| B-4 | 실패 사례 4종에서 이전 논문이 유지된다: PDF 아님, 한도 초과, 스캔본(또는 글자 없음), 같은 파일 재업로드 | 각 1회 시험 |
| B-5 | 한국어 질문으로 영어 논문(실험용 논문 2)을 검색한다 | §10.2 |
| B-6 | 봇을 껐다 켜도 현재 논문이 유지된다 (인덱스가 디스크에 있음) | 재시작 후 질문 |
| B-7 | `UPLOAD_ENABLED=0`이면 업로드에 반응하지 않는다 | 한 번 확인 |

### 10.2 평가 세트

| 대상 | 질문 수 | 비고 |
|---|---|---|
| 실험용 논문 1 (한국어) | 20 | 아래 구성 |
| 실험용 논문 2 (공개 영어) | 10 | 한국어 질문으로 영어 논문을 찾는 **교차 언어 점검** |

실험용 논문 1의 20개 구성: 사실형(수치·설정) 6, 설명형(방법·이유) 4, 한계·결론형 2, 표·수식에 의존하는 질문 2(추출 한계 확인용), 후속 질문 3(스레드 기억), **논문에 없는 질문 3**.

- 질문은 **논문을 읽고 정답이 있는 PDF 쪽 번호와 함께** 먼저 적는다. (결과를 보고 정답을 정하지 않는다)
- 질문과 정답 쪽 번호만 저장소에 올린다. 논문 본문을 인용하지 않는다.
- **검색 확인은 슬랙의 `@봇 검색 질문`**(LLM 없이 상위 3개 조각과 거리만 보여 주는 기준 코드의 기능)으로 한다. 정답 쪽이 상위 3개에 들어 있으면 hit@3이다. 모델 답과 분리해서 볼 수 있다.

기록하는 항목(질문마다): 분류 결과(논문/일반 …), 상위 3개의 쪽, hit@3, 답의 정확성(○ / △ 일부 / ×), "찾지 못했습니다" 여부, 근거 밖 내용을 덧붙였는지, 소요 시간.

- **수치 목표를 미리 정하지 않는다.** 첫 실행 결과를 기준선으로 삼고, 오답과 개선 시도를 함께 적는다. (기준 코드 README도 "이런 오답이 있었다"를 적는 것이 평가 재료라고 한다.)
- 기준 코드는 `TOP_K = 3`, 500자 조각이라 LLM에 전달되는 근거가 약 1,500자다. 논문에서는 짧을 수 있다. 평가에서 hit은 되는데 답이 부족하면 `TOP_K`(기준 파일 수정)를 늘리는 시도를 기록한다.
- 분할 설정 비교(500/50 vs 800/100)는 **기준 코드 값을 그대로 쓰기로 하면서 필수에서 뺐다.** 시간이 남으면 P3로 한다.

### 10.3 단위 확인 (PDF 없이 가능한 것)

- `swap_in`: 임시 폴더로 교체·실패 되돌림·시작 복구를 확인한다. (슬랙, Ollama 없이 가능)
- 파일 이름 정리, 크기 누적 제한, 호스트 검사(`slack.com`이 아니면 토큰을 보내지 않음)는 작은 함수로 분리해 합성 입력으로 확인한다.

## 11. 일정 (2026-11-30 밤 → 12-04 제출)

| 날짜 | 할 일 |
|---|---|
| **11/30 (월) 밤** | ☐ 교수님 파일과 `faiss_io.py`를 저장소 루트로 가져오기 ☐ `requirements.txt` 정리, 설치 ☐ `.gitignore` 줄 추가 ☐ `my_data/`에 실험용 논문 1 한 편 ☐ `build_my_index.py --show` (한글 추출 확인) ☐ `bot_config.py` 값 반영 ☐ `build_my_index.py` → `bot_graph.py --no-mcp` |
| **12/1 (화)** | ☐ `slack_agent_bot.py --no-mcp`로 슬랙 질문·답·근거 확인과 캡처 **← 여기까지가 요건 충족** ☐ 기준 봇을 끄고 M0 에코 테스트 (10~15분) ☐ 평가 질문 20개와 정답 쪽 번호 작성 |
| **12/2 (수)** | ☐ `paper_upload.py` 구현 (P0-B) ☐ 실험용 논문 2 업로드·교체 시험, 실패 사례 4종 ☐ (여유 있으면) `현재 논문`, `기본 논문` |
| **12/3 (목)** | ☐ 평가 실행과 오답 기록 ☐ (선택) MCP 켜서 확인, `ollama ps`·`nvidia-smi` VRAM 실측 ☐ README에 실측값 채우기, 최종 캡처 |
| **12/4 (금)** | ☐ 제출물 점검만 한다. **새 기능을 넣지 않는다.** ☐ 제출 |

**중단선**: 12/2 저녁까지 업로드가 안정적으로 돌지 않으면 업로드는 접고 기본 논문으로 제출한다. 시도한 내용, 확인된 슬랙 동작, 한계를 README에 적는다. 기본 논문 요건(P0-A)이 이미 끝나 있으므로 제출은 성립한다.

**제출물** (기준 코드 README 기준, 13주차 체크리스트 "최종 제출 미리 보기"로 확인 필요): `build_my_index.py --show` 출력, `bot_graph.py --no-mcp` 출력, 슬랙 대화 캡처, README. LangSmith 캡처는 제외되었다고 되어 있다.

## 12. 위험과 확인할 것

### 12.1 위험

| # | 위험 | 가능성·영향 | 대응 |
|---|---|---|---|
| R1 | `file_shared` 이벤트가 오지 않거나 필요한 정보가 없음 | 확인 필요 / 업로드 불가 | M0에서 먼저 확인. 중단선 |
| R2 | 다운로드 응답이 PDF가 아닌 HTML(권한·로그인 페이지) | 중 / 업로드 불가 | `%PDF` 검사, 권한·재설치 점검 |
| R3 | 한국어 PDF 추출 품질(글자 깨짐, 단 섞임) | 중 / 답 품질 | `--show`로 첫날 확인. §5.3 |
| R4 | 소형 모델(gemma3:4b)이 근거 밖 내용을 덧붙이거나 "찾지 못했습니다"를 어긋나게 판정 | 높음(기준 README에 기록됨) / 신뢰도 | `📚 근거`와 `경로`를 같이 보여 주고, 사례를 기록 |
| R5 | 논문 질문이 `일반`으로 분류되어 논문 밖 지식으로 답함 (B1) | 중 | 예시 보강, 평가에서 계수, README 한계 |
| R6 | VRAM 부족, 응답 시간 (노트북 GPU는 6GB일 수 있음) | 확인 필요 | `ollama ps`, `nvidia-smi` 실측. MCP는 마지막 |
| R7 | 일정 (제출까지 4일, 여유 없음) | 높음 | 우선순위 P0-A → P0-B, 중단선, 12/4 새 기능 금지 |
| R8 | Windows에서 폴더 `rename` 실패(다른 프로세스가 열고 있음) | 낮음 / 교체 실패 | 되돌림 로직, 실패 안내 |
| R9 | 같은 앱 토큰으로 다른 봇(9·10주차 봇, 에코 테스트)을 동시에 켜서 이벤트가 갈림 | 중 | 하나만 켠다 |
| R10 | 인덱스·PDF가 공개 저장소에 올라감 | 낮음 / 큼 | `.gitignore`, 커밋 전 `git status` |

### 12.2 결정 목록

| # | 결정 | 이유 |
|---|---|---|
| D1 | 기준 코드를 가져와 시작 | 요건 충족 경로가 이미 검증되어 있음(기준 README의 실행 결과). 4일 안에 새로 만드는 것보다 위험이 작다 |
| D2 | 기본 논문 = `my_data/` 한 편, 업로드 = 확장 | "고정 데이터 파일" 질문에 답하고, 업로드가 막혀도 제출 가능 |
| D3 | 인덱스·분할·메타데이터는 기준 코드 값 | `--show`와 봇이 읽는 인덱스가 일치해야 하고, 두 경로(기본·업로드)가 같은 코드를 씀 |
| D4 | 인덱스를 폴더째 교체(swap), `paper.json`은 인덱스 폴더 안에 | 교체가 한 동작이고 정보와 인덱스가 어긋나지 않음. `paper_id` 필터가 필요 없음 |
| D5 | 이전 논문은 삭제하고 복구하지 않음 | "한 번에 한 편", 단순함. 기본 논문은 `기본 논문` 명령(P2)이나 `build_my_index.py`로 다시 만든다 |
| D6 | PDF가 아닌 파일에도 안내한다 | 시험 채널 하나에서만 쓰므로 소음보다 안내가 낫다. 거슬리면 조용히 무시로 바꾼다 |
| D7 | 한도 20MB, 60쪽 (초기값) | 처리 시간 실측 후 조정 |
| D8 | 임시 PDF는 처리 후 삭제 | 인덱스 폴더가 이미 사본이므로 저장 위치를 줄인다 |
| D9 | LangSmith는 선택(기본 끔) | 제출물에서 빠짐. 켜면 논문 내용이 외부 서버에 기록됨 |
| D10 | MCP는 마지막에 판단 | 기준 코드의 권고(RAG 먼저), VRAM 미확인 |
| D11 | DM·비공개 채널 업로드는 시험하지 않음 | 범위 축소 |
| D12 | 기준 파일 수정은 `slack_agent_bot.py` 몇 줄 | 차이를 `git diff`로 설명할 수 있게 |

### 12.3 확인해야 할 것

| # | 질문 | 누구에게 | 영향 |
|---|---|---|---|
| Q1 | 11/27 점검에서 고정 데이터 파일이 필수라고 하셨는가, 업로드 확장을 해도 되는가 | 사용자 → 교수님 | 방향. 현재 계획은 어느 쪽이든 성립한다(기본 논문이 고정 파일 역할) |
| Q2 | 13주차 체크리스트 "최종 제출 미리 보기"의 제출물 목록 | 사용자 | §11 제출물 |
| Q3 | 메모 도구를 켜 두는 것으로 "MCP 1개 이상"이 충족되는가 | 교수님 | §7 |
| Q4 | 수업 자료(교수님 코드)를 공개 저장소에 올려도 되는가 | 교수님 | 위치(공개/비공개) |
| Q5 | 13주차 상위 `requirements.txt` 내용 | 사용자 | §8.2 |

## 13. 이전 명세(11/26)에서 달라진 점

| 항목 | 11/26 명세 | 지금 |
|---|---|---|
| 기반 | 처음부터 구현 (`app.py`, `ingest.py`, `store.py`, `qa.py`, `slack_handlers.py`, …) | 교수님 기준 코드 + 새 파일 `paper_upload.py` 하나 |
| 벡터 저장소 | Chroma, `paper_id` 필터 | FAISS, 폴더째 교체. 읽는 인덱스에 논문이 한 편뿐이라 필터 불필요 |
| 분할 | 800/100(초안), 전처리(머리글·참고문헌 제외) | 500/50 기준 코드 값. 전처리는 보류(§5.3) |
| 메타데이터 | 7개 (`source`, `title`, `page`, `section`, `paper_id`, `chunk_id`, `splitter`) | 3개 (`source`, `page`, `chunk_id`). 출처는 `파일명 p.N` |
| 현재 논문 정보 | `current.json` 포인터 + 임시 컬렉션 | 인덱스 폴더 안의 `paper.json` |
| 그래프·대화 | LangGraph 미사용, 단일 턴 | 기준 코드의 LangGraph, 스레드 기억(`InMemorySaver`) |
| 시작 상태 | 논문 없음 안내, `REFERENCE_PAPER_PATH` | 기본 논문(`my_data/`)이 항상 있음. 두 장치 삭제 |
| 출처 표기 | 코드가 `[N] 제목, PDF p.N` 각주를 만듦 | 기준 코드의 `📚 근거` 줄(`source_label`) + 모델이 본문에 쓰는 출처 |
| LangSmith | 필수, 캡처 3종 제출 | 선택. 캡처 제출 제외 |
| 평가 | 20문항 + 분할 비교 + 영어 논문 | 20문항(논문 1) + 10문항(논문 2) + 검색 모드로 hit@3. 분할 비교는 P3 |
| 실패 시 | 이전 논문 유지 | 같음 |
