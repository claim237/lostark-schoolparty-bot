# raids.py
# 로스트아크 레이드 / 난이도 설정 파일
#
# (파이썬 3.10 미만에서도 str | None 같은 최신 타입 문법을 쓸 수 있게 해줍니다)
from __future__ import annotations

import os
from datetime import datetime

from config import KST
#
# 여기만 수정하면 봇 전체(레이드 선택 메뉴, 난이도 선택 메뉴)에 자동으로 반영됩니다.
# 로스트아크는 업데이트가 잦은 게임이라, 새 레이드가 나오거나 특정 난이도가
# 삭제/추가되면 아래 딕셔너리만 고쳐주면 됩니다. (코드의 다른 부분은 손댈 필요 없음)
#
# 구조: { "카테고리": { "레이드 이름": ["난이도1", "난이도2", ...] } }
# 2026년 8월 기준 정보로 채워져 있습니다. (출처: 로스트아크 공식 가이드 / 나무위키)

RAIDS: dict[str, dict[str, list[str]]] = {
    "카제로스 레이드": {
        "4막: 파멸의 성채": ["노말", "하드"],
        "종막: 최후의 날": ["노말", "하드", "더 퍼스트"],
        # 기간 한정 이벤트성 컨텐츠라 이름 앞에 "(이벤트)"를 붙여 구분합니다.
        "(이벤트) 3막 익스트림": ["노말", "하드", "나이트메어"],
        "(이벤트) 종막 익스트림": ["노말", "하드", "나이트메어"],
    },
    "그림자 레이드": {
        "고통의 마녀, 세르카": ["노말", "하드", "나이트메어"],
        "죽음의 계율자, 벨가르딘": ["노말", "하드", "나이트메어"],
    },
    "어비스 던전": {
        "지평의 성당": ["1단계", "2단계", "3단계"],
    },
}

# 레이드별 최대 인원 (요청자 본인 포함, 난이도 상관없이 동일). 여기 없는 레이드는
# PARTY_SIZE_DEFAULT를 씁니다.
PARTY_SIZE: dict[str, int] = {
    # 카제로스 레이드 (전부 8인)
    "4막: 파멸의 성채": 8,
    "종막: 최후의 날": 8,
    "(이벤트) 3막 익스트림": 8,
    "(이벤트) 종막 익스트림": 8,
    # 그림자 레이드
    "고통의 마녀, 세르카": 4,
    "죽음의 계율자, 벨가르딘": 8,
    # 어비스 던전
    "지평의 성당": 4,
}
PARTY_SIZE_DEFAULT = 4

# 포럼 채널에 쓰는 태그 이름은 레이드 이름 그대로 쓰면 너무 길고 겹치는 부분이 많아서,
# 짧게 줄인 이름을 따로 둡니다. (포럼 채널의 태그 필터 UI에서 한눈에 보기 좋으라고)
# 여기 없는 레이드는 원래 이름을 그대로 태그 이름으로 씁니다.
TAG_NAME: dict[str, str] = {
    "4막: 파멸의 성채": "4막",
    "종막: 최후의 날": "종막",
    "(이벤트) 3막 익스트림": "3막 익스트림",
    "(이벤트) 종막 익스트림": "종막 익스트림",
    "고통의 마녀, 세르카": "세르카",
    "죽음의 계율자, 벨가르딘": "벨가르딘",
}


def tag_name_of(raid_name: str) -> str:
    """포럼 채널 태그로 쓸 짧은 이름을 반환합니다."""
    return TAG_NAME.get(raid_name, raid_name)


def all_raid_names() -> list[str]:
    """모든 레이드 이름을 카테고리 구분 없이 하나의 리스트로 반환합니다."""
    names: list[str] = []
    for raids in RAIDS.values():
        names.extend(raids.keys())
    return names


# 기간 한정 레이드의 "모집 마감 시각"(KST). 이 시각이 지나면 레이드 선택 메뉴에서 자동으로 빠집니다.
# 정기 점검(수요일 06:00) 시작 시각 기준입니다. 미리 모집할 수 있게 "시작 시각"은 따로 두지 않았습니다.
# 다음 기간제 레이드가 나오면 여기 한 줄만 추가하면 됩니다.
# 출처: 스마일게이트 뉴스룸 / 인벤 (3막 익스트림 9/23~10/21, 종막 익스트림 10/21~11/18)
RAID_AVAILABLE_UNTIL: dict[str, datetime] = {
    "(이벤트) 3막 익스트림": datetime(2026, 10, 21, 6, 0, tzinfo=KST),
    "(이벤트) 종막 익스트림": datetime(2026, 11, 18, 6, 0, tzinfo=KST),
}


def is_raid_available(raid_name: str, now: datetime | None = None) -> bool:
    """기간 한정 레이드가 아직 모집 가능한지 확인합니다. 기간이 없는 레이드는 항상 True."""
    until = RAID_AVAILABLE_UNTIL.get(raid_name)
    if until is None:
        return True
    now = now or datetime.now(KST)
    return now < until


def available_raid_names(now: datetime | None = None) -> list[str]:
    """지금 모집할 수 있는 레이드 이름만 반환합니다. (레이드 선택 메뉴용)"""
    return [name for name in all_raid_names() if is_raid_available(name, now)]


def category_of(raid_name: str) -> str | None:
    for category, raids in RAIDS.items():
        if raid_name in raids:
            return category
    return None


def difficulties_of(raid_name: str) -> list[str]:
    for raids in RAIDS.values():
        if raid_name in raids:
            return raids[raid_name]
    return []


# 레이드·난이도별 입장 최소 아이템 레벨.
# TODO: 시즌/밸런스 패치마다 공식 가이드와 값이 맞는지 운영자가 확인·갱신하세요.
# 아래 값은 2026년 공개 자료(공식 가이드·뉴스룸·커뮤니티 정리) 기준 초안입니다.
MIN_ITEM_LEVEL: dict[str, dict[str, float]] = {
    "4막: 파멸의 성채": {"노말": 1700, "하드": 1720},
    "종막: 최후의 날": {
        "노말": 1710,
        "하드": 1730,
        # TODO: 더 퍼스트 입장 레벨 공식 수치 재확인 필요
        "더 퍼스트": 1730,
    },
    "(이벤트) 3막 익스트림": {"노말": 1730, "하드": 1770, "나이트메어": 1780},
    "(이벤트) 종막 익스트림": {"노말": 1730, "하드": 1770, "나이트메어": 1780},
    "고통의 마녀, 세르카": {"노말": 1710, "하드": 1730, "나이트메어": 1740},
    "죽음의 계율자, 벨가르딘": {"노말": 1750, "하드": 1770, "나이트메어": 1780},
    "지평의 성당": {"1단계": 1700, "2단계": 1720, "3단계": 1750},
}


def min_item_level_of(raid_name: str, difficulty: str) -> float | None:
    """레이드·난이도 문자열은 strip 후 조회합니다. (저장 JSON 공백 등에도 안전하게)"""
    raid = (raid_name or "").strip()
    diff = (difficulty or "").strip()
    return MIN_ITEM_LEVEL.get(raid, {}).get(diff)


def is_item_level_eligible(raid_name: str, difficulty: str, item_level: float) -> bool:
    """생성(레이드 필터)과 참가(캐릭터 필터)가 공유하는 입장 가능 여부 판정."""
    required = min_item_level_of(raid_name, difficulty)
    return required is None or item_level >= required


def difficulties_for_item_level(raid_name: str, item_level: float) -> list[str]:
    """아이템 레벨로 입장 가능한 난이도만 반환합니다. 표에 없는 난이도는 통과시킵니다."""
    return [
        diff
        for diff in difficulties_of(raid_name)
        if is_item_level_eligible(raid_name, diff, item_level)
    ]


def available_raid_names_for_item_level(
    item_level: float, now: datetime | None = None
) -> list[str]:
    """모집 가능하고, 입장 가능한 난이도가 하나라도 있는 레이드만 반환합니다."""
    return [
        name
        for name in available_raid_names(now)
        if difficulties_for_item_level(name, item_level)
    ]


def filter_characters_for_raid(
    characters: list,
    raid_name: str,
    difficulty: str,
    *,
    item_level_attr: str = "item_level",
) -> list:
    """원정대 캐릭터 목록에서 해당 레이드·난이도 최소 아이템 레벨 이상만 남깁니다.
    characters 항목은 item_level(또는 item_level_attr) 속성을 가진 객체여야 합니다."""
    return [
        c
        for c in characters
        if is_item_level_eligible(raid_name, difficulty, float(getattr(c, item_level_attr)))
    ]


def party_size_of(raid_name: str) -> int:
    """레이드의 최대 인원(요청자 본인 포함, 난이도 상관없이 동일)을 반환합니다."""
    return PARTY_SIZE.get(raid_name, PARTY_SIZE_DEFAULT)


# 전체 인원 기준 딜러/서포터 정원 (요청자 본인 포함). 8인은 딜러 6 · 서포터 2,
# 4인은 딜러 3 · 서포터 1 (둘 다 딜러:서포터 = 3:1 비율). 여기 없는 인원수는
# 같은 3:1 비율로 자동 계산합니다.
ROLE_SPLIT: dict[int, tuple[int, int]] = {
    8: (6, 2),
    4: (3, 1),
}


def role_caps_of(raid_name: str) -> tuple[int, int]:
    """(딜러 정원, 서포터 정원)을 반환합니다."""
    total = party_size_of(raid_name)
    if total in ROLE_SPLIT:
        return ROLE_SPLIT[total]
    support_cap = max(1, round(total / 4))
    return total - support_cap, support_cap


# 레이드별 대표 이미지 (나무위키 각 레이드 문서 개요의 대표 이미지 URL). embed 오른쪽 위
# 썸네일로 씁니다. 이벤트성 익스트림 두 개는 같은 보스라 원본 막의 이미지를 그대로 씁니다.
# 나무위키 CDN(i.namu.wiki)이 이미지를 옮기거나 삭제하면 깨질 수 있으니, 썸네일이 안 보이면
# 이 URL을 최신 나무위키 문서의 og:image로 다시 바꿔주면 됩니다.
RAID_IMAGE: dict[str, str] = {
    "4막: 파멸의 성채": (
        "https://i.namu.wiki/i/fj8U0WHHHnQ1GoqTQhj3oc9KC1KFXuX6UAGjKjuExLCDbaLJnSTiJU8J7POIPtbGz1NH5YHTbyS7WqKI9LNgx6KUc8Rcc4WX8RlBl-MdeDWGMa5GG4a7uddaKM7-Hu3JKK3asT8hb0TnXlgZ0uZQRQ.webp"
    ),
    "종막: 최후의 날": (
        "https://i.namu.wiki/i/jqLKNq50gRA8OI-Yf2UZJ9gT-YLKvMUygd8x8CdinV9watS0tY3fE_5qUxwCuhmwzO3AW2mKx1J8SJFR5Pro6dW88XBb305AXJjoIDVyjvcmhydqC7cWK1nuwcT4vBRpIZFMKYCXEoBcShaNPSAHXA.webp"
    ),
    "(이벤트) 3막 익스트림": (
        "https://i.namu.wiki/i/ANh33R9W4DmxeuPXmOdcmxrDOR3kmjEDEV3XClzl9dBQMp8Ou5wb13CMTjTnIGbsUCHpcmTjTBtMiI_GVmXPz2IXQR_wSSJREMagTicTF6Amfu0Kp-MXfbhwwXYOMAIHBtz4cATi-YE29cJrNQzfeg.webp"
    ),
    "(이벤트) 종막 익스트림": (
        "https://i.namu.wiki/i/jqLKNq50gRA8OI-Yf2UZJ9gT-YLKvMUygd8x8CdinV9watS0tY3fE_5qUxwCuhmwzO3AW2mKx1J8SJFR5Pro6dW88XBb305AXJjoIDVyjvcmhydqC7cWK1nuwcT4vBRpIZFMKYCXEoBcShaNPSAHXA.webp"
    ),
    "고통의 마녀, 세르카": (
        "https://i.namu.wiki/i/W8AdKzs6KKsuOx8nDg61WdnJaTi6k_GGluryXLD2bauErazXiICPmSTP7S8mrxOsSNdsSb9rFvyJlSl_f0x4Xk7qSNmr-MJGb7GEbpR0zaQ-PdE8O9NzWSUB0qtOJjUfGvmisWubfl-7f1p_IbpavQ.webp"
    ),
    "죽음의 계율자, 벨가르딘": (
        "https://i.namu.wiki/i/Y_MG8411Kzgl7iuTAGKtu5D2SX9oatPNrnfrcGquUCobG0iHLujFIEKTg2IdOYgGHfjnNsQX3I2BMBFSe1y65rPXRQMLHzWVKyvdi6_0DTUHk47sMureBudYJOyDjGTNtkTnnY1vX4rTy6qXSB3CJQ.webp"
    ),
    "지평의 성당": (
        "https://i.namu.wiki/i/kzX5QMbLk4eraDXvuJZibVyd1tT_O4iVptCmgi45KipeEqppXtHVyA8VVsI1rx80H-z1UuVQ_DcYIVkBgNzDunQ7NXOnqSTMZQW6Ue3Laf7vI3qEVYMd_2LoLZi80xMtjKuJ_xVrj7Kw2mGTtVIGmg.webp"
    ),
}


def image_of(raid_name: str) -> str | None:
    """레이드 대표 이미지 URL을 반환합니다. (아래 로컬 첨부 이미지가 없는 레이드에만 씁니다.)"""
    return RAID_IMAGE.get(raid_name)


# 나무위키 이미지는 외부(디스코드 서버)에서 항상 안정적으로 불러와지는 게 아니라서(핫링크가
# 막히거나 URL이 바뀌는 경우가 있었음), 사용자가 직접 준 로스트아크 공식 시즌 아트를
# assets/raids/ 에 넣어두고 매 메시지에 파일로 함께 첨부하는 방식으로 바꿨습니다. 이렇게
# 올린 이미지는 디스코드 자체 CDN에 저장되기 때문에 외부 핫링크 문제가 없습니다.
# 여기 있는 레이드는 RAID_IMAGE(URL)보다 우선합니다.
ASSETS_DIR = os.path.join(os.path.dirname(__file__), "assets", "raids")

RAID_IMAGE_ASSET: dict[str, str] = {
    "종막: 최후의 날": "jongmak.webp",
    "(이벤트) 종막 익스트림": "jongmak.webp",
    "고통의 마녀, 세르카": "serka.webp",
    "죽음의 계율자, 벨가르딘": "belgardin.webp",
    "지평의 성당": "jipyeong.webp",
}


def image_asset_filename_of(raid_name: str) -> str | None:
    """로컬로 들고 있는 레이드 이미지 파일명(assets/raids/ 기준)을 반환합니다. 없으면 None."""
    return RAID_IMAGE_ASSET.get(raid_name)


def image_asset_path_of(raid_name: str) -> str | None:
    """로컬 레이드 이미지 파일의 전체 경로를 반환합니다. 파일명이 없거나 실제로 파일이
    존재하지 않으면 None."""
    filename = image_asset_filename_of(raid_name)
    if not filename:
        return None
    path = os.path.join(ASSETS_DIR, filename)
    return path if os.path.exists(path) else None


# discord.py의 Select는 옵션 라벨 25자, 옵션 개수 25개 제한이 있습니다.
# 현재 레이드 총 개수를 미리 확인해두면 (25개 넘어가면 카테고리별로 나눠야 함) 유용합니다.
TOTAL_RAID_COUNT = len(all_raid_names())

if TOTAL_RAID_COUNT > 25:
    raise ValueError(
        f"레이드 개수가 {TOTAL_RAID_COUNT}개로 Discord Select 최대 옵션(25개)을 초과합니다. "
        "views.py의 RaidSelect를 카테고리별 다단계 선택으로 변경해야 합니다."
    )
