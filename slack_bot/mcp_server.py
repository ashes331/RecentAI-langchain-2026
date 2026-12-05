"""[13주차 · 미니 프로젝트 ③] MCP 서버 — 봇이 쓰는 «새싹이 급수» 도구 세 개 (FastMCP)

   9주차 mcp_test/mcp_server.py 와 같은 모양입니다.  @mcp.tool 을 붙이면 MCP 도구가 됩니다.

       도구                하는 일                                   승인
       watering_advice     토양 수분(%)으로 급수 필요 여부 · 양 · 제한 (읽기)   필요 없음
       record_watering     급수 기록 하나 추가 (쓰기)                   ⏸ 필요 — bot_graph.DANGEROUS
       list_watering_log   급수 기록 보기 (읽기)                        필요 없음

   ★ 급수 규칙은 기본 문서 새싹이_사용설명서.pdf p.2 의 문장만 옮겼습니다:
     토양 수분이 30 퍼센트 아래로 떨어지면 한 번에 80 밀리리터, 같은 날 최대 2 회, 급수 사이 최소 4 시간.

   ★ 승인(interrupt)은 이 서버가 아니라 봇 그래프(bot_graph.py 의 tools 노드)에서 겁니다.
     MCP 서버는 «무엇을 할 수 있나» 만 내놓고, «해도 되나» 는 봇이 사람에게 묻습니다 (9주차 방어 ④).

   급수 기록은 이 폴더의 watering_log.json 에 저장됩니다 (없으면 처음 쓸 때 만들어집니다).

  ⚠️ 이 파일은 직접 실행하지 않습니다. bot_graph.py 가 자식 프로세스로 띄우고, 끝나면 종료합니다.
  ⚠️ 이 파일에서는 print() 를 쓰지 않습니다 — stdio 전송은 표준출력이 곧 통신 통로입니다 (9주차).
"""

import json
from datetime import datetime
from pathlib import Path

from fastmcp import FastMCP

LOG = Path(__file__).with_name("watering_log.json")

# 새싹이_사용설명서.pdf p.2 «4. 자동 급수» 의 값 — 문서에 없는 규칙은 넣지 않는다
DRY_BELOW = 30       # 토양 수분이 이 값(%) 아래로 떨어지면 급수
ONCE_ML = 80         # 한 번에 주는 양
MAX_PER_DAY = 2      # 같은 날 최대 횟수
MIN_GAP_HOURS = 4    # 급수 사이 최소 간격
SOURCE = "(새싹이_사용설명서.pdf p.2 기준)"

mcp = FastMCP("sprout-watering")


def _load() -> list[dict]:
    if not LOG.exists():
        return []
    return json.loads(LOG.read_text(encoding="utf-8"))


def _save(log: list[dict]) -> None:
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")


@mcp.tool
def watering_advice(soil_moisture_percent: int) -> str:
    """토양 수분(%)을 받아 물을 줘야 하는지와 얼마나 줄지 알려 준다. soil_moisture_percent 는 0~100 사이의 토양 수분 숫자다."""
    if not 0 <= soil_moisture_percent <= 100:
        return "토양 수분은 0~100 사이의 숫자로 알려 주세요."
    if soil_moisture_percent >= DRY_BELOW:
        return (f"토양 수분이 {soil_moisture_percent}%로 {DRY_BELOW}% 아래가 아니므로 급수가 필요하지 않습니다. "
                f"{SOURCE}")
    return (f"토양 수분이 {soil_moisture_percent}%로 {DRY_BELOW}% 아래이므로 한 번에 {ONCE_ML}mL를 줍니다. "
            f"같은 날 최대 {MAX_PER_DAY}회까지이고, 급수 사이에는 최소 {MIN_GAP_HOURS}시간을 기다립니다. {SOURCE}")


@mcp.tool
def record_watering(amount_ml: int) -> str:
    """급수한 양(mL)을 기록한다. amount_ml 은 사용자가 말한 물의 양(1~500 사이 숫자)이다."""
    if not 1 <= amount_ml <= 500:
        return "급수량은 1~500mL 사이의 숫자로 알려 주세요. 기록하지 않았습니다."
    log = _load()
    new_id = max((r["id"] for r in log), default=0) + 1
    log.append({"id": new_id, "ml": amount_ml, "at": datetime.now().strftime("%m-%d %H:%M")})
    _save(log)
    return f"{new_id}번 급수 기록을 저장했습니다: {amount_ml}mL"


@mcp.tool
def list_watering_log() -> str:
    """저장된 급수 기록을 번호와 함께 보여 준다."""
    log = _load()
    if not log:
        return "급수 기록이 없습니다."
    return "\n".join(f"{r['id']}. {r['ml']}mL  ({r['at']})" for r in log)


if __name__ == "__main__":
    mcp.run(show_banner=False)
