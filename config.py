# config.py
# 환경변수(.env)에서 설정값을 읽어옵니다.

from __future__ import annotations

import os
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN: str = os.environ.get("DISCORD_TOKEN", "")

# 로스트아크 오픈 API JWT. 비어 있으면 캐릭터 연동(원정대 조회)을 쓰지 않고 기존 수동 선택 흐름을 씁니다.
# 이 값은 로그·에러 메시지·임베드에 절대 출력하지 마세요.
LOSTARK_API_KEY: str = os.environ.get("LOSTARK_API_KEY", "").strip()


def lostark_api_configured() -> bool:
    return bool(LOSTARK_API_KEY)


# 요청 가능 여부를 판단할 "캐릭터 인증 완료" 역할 이름.
# 스크린샷의 "캐릭터 인증(인증O)이 완료된 유저만 요청 가능합니다" 안내에 대응합니다.
VERIFIED_ROLE_NAME: str = os.environ.get("VERIFIED_ROLE_NAME", "인증완료")

# 인증 역할 체크를 실제로 강제할지 여부. 서버에 아직 인증 시스템/역할이 없는
# 테스트 단계에서는 false로 두면 아무나 요청·동참할 수 있습니다.
# 나중에 인증 시스템을 붙이면 .env에서 true로 바꾸기만 하면 됩니다 (코드 수정 불필요).
REQUIRE_VERIFIED_ROLE: bool = os.environ.get("REQUIRE_VERIFIED_ROLE", "false").strip().lower() in (
    "1",
    "true",
    "yes",
)

# 레이드 요청이 올라올 채널 ID. 비워두면 패널이 있는 채널에 그대로 올립니다.
# 일반 텍스트 채널은 물론 포럼 채널 ID도 넣을 수 있습니다 — 포럼이면 요청마다
# 레이드 이름 태그가 붙은 새 게시글(스레드)로 올라갑니다.
_request_channel_id = os.environ.get("REQUEST_CHANNEL_ID", "").strip()
REQUEST_CHANNEL_ID: int | None = int(_request_channel_id) if _request_channel_id else None

# 날짜 선택 범위 (오늘 포함 며칠 앞까지 보여줄지) / 한 번에 고를 수 있는 최대 날짜 개수
DATE_RANGE_DAYS: int = int(os.environ.get("DATE_RANGE_DAYS", "14"))
MAX_DATE_SELECTIONS: int = int(os.environ.get("MAX_DATE_SELECTIONS", "5"))

KST = ZoneInfo("Asia/Seoul")

# 신입 길드원 자동 전환. 서버에 들어온 지 이 일수가 지나면 '신입 길드원'을 빼고 '길드원'을 붙입니다.
# 0으로 두면 자동 전환을 끕니다.
NEWBIE_PROMOTE_DAYS: int = int(os.environ.get("NEWBIE_PROMOTE_DAYS", "7"))
NEWBIE_ROLE_NAME: str = os.environ.get("NEWBIE_ROLE_NAME", "신입 길드원")
MEMBER_ROLE_NAME: str = os.environ.get("MEMBER_ROLE_NAME", "길드원")

# 신입→길드원 승급 알림을 올릴 채널. 비우면 알림을 올리지 않습니다.
_promotion_channel_id = os.environ.get("PROMOTION_CHANNEL_ID", "1495563204024336534").strip()
PROMOTION_CHANNEL_ID: int | None = int(_promotion_channel_id) if _promotion_channel_id else None

# TTS 전용 텍스트 채널. 값이 있으면 이 채널에서만 명령과 자동 읽기가 동작합니다.
# .env에서 비우거나 0으로 두면 /입장 채널과 음성 채널 채팅을 읽는 이전 동작으로 돌아갑니다.
_tts_channel_id = os.environ.get("TTS_CHANNEL_ID", "1584474905255346227").strip()
TTS_CHANNEL_ID: int = int(_tts_channel_id) if _tts_channel_id else 0

# 한 메시지를 TTS로 읽을 최대 글자 수. 넘치면 뒤를 자릅니다.
TTS_MAX_CHARS: int = int(os.environ.get("TTS_MAX_CHARS", "150"))
