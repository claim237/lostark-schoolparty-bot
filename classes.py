# classes.py
# 역할(딜러/서포터)별 로스트아크 직업(전직) 목록입니다.
#
# 2026년 9월 기준 정보로 채워져 있습니다. (출처: 나무위키 로스트아크/클래스 문서)
# 서포터는 바드 / 홀리나이트 / 발키리 / 도화가 4개뿐이고, 나머지는 전부 딜러입니다.
# ("가디언나이트"는 탱커 포지션에 가깝지만, 서버에서는 딜러 참가 쪽에 포함해서 씁니다.)
#
# 여기만 고치면 역할 선택 후 뜨는 직업 선택 메뉴에 자동으로 반영됩니다.
#
# 주의: 디스코드 셀렉트 메뉴는 옵션을 25개까지만 담을 수 있습니다. 한 역할의 직업
# 개수가 25개를 넘으면(예: 가디언나이트 추가로 딜러가 26개가 됨) views.py가
# class_option_groups()로 여러 개의 셀렉트 메뉴로 나눠서 보여줍니다.

from __future__ import annotations

import math

MAX_SELECT_OPTIONS = 25

CLASSES: dict[str, list[str]] = {
    "딜러": [
        # 전사
        "버서커", "디스트로이어", "워로드", "슬레이어", "가디언나이트",
        # 무도가
        "배틀마스터", "인파이터", "기공사", "창술사", "스트라이커", "브레이커",
        # 헌터
        "데빌헌터", "블래스터", "호크아이", "스카우터", "건슬링어",
        # 마법사
        "서머너", "아르카나", "소서리스",
        # 암살자
        "데모닉", "블레이드", "리퍼", "소울이터",
        # 스페셜리스트
        "기상술사", "환수사", "차원술사",
    ],
    "서포터": [
        "바드", "홀리나이트", "발키리", "도화가",
    ],
}


def classes_of(role: str) -> list[str]:
    return CLASSES.get(role, [])


def role_of(klass: str) -> str | None:
    """직업 이름으로 역할(딜러/서포터)을 찾습니다. 목록에 없으면 None."""
    for role, classes in CLASSES.items():
        if klass in classes:
            return role
    return None


def class_option_groups(role: str) -> list[list[str]]:
    """role의 직업 목록을, 디스코드 셀렉트 메뉴 하나에 들어갈 수 있는 25개 이하의
    그룹들로 나눠서 반환합니다. 25개 이하면 그룹이 하나뿐입니다(기존과 동일하게
    셀렉트 메뉴 하나). 그룹을 최대한 균등하게 나눠서, 마지막 그룹만 1~2개 남는
    어색한 모양을 피합니다."""
    classes = classes_of(role)
    if not classes:
        return []
    n_groups = math.ceil(len(classes) / MAX_SELECT_OPTIONS)
    size = math.ceil(len(classes) / n_groups)
    return [classes[i : i + size] for i in range(0, len(classes), size)]
