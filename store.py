# store.py
# 레이드 요청 데이터를 메모리에 들고 있으면서 requests.json 파일로 백업/복구하는
# 아주 단순한 저장소입니다. (규모가 커지면 SQLite 등으로 교체하는 것을 권장합니다.)

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional

# 데이터 파일 위치. 도커로 돌릴 때는 볼륨을 마운트한 경로를 DATA_FILE 환경변수로 넘겨주세요.
DATA_FILE = os.environ.get(
    "DATA_FILE", os.path.join(os.path.dirname(__file__), "requests.json")
)

STATUS_OPEN = "모집중"
STATUS_CLOSED = "모집마감"
STATUS_DONE = "완료"
# 버튼이 남아 있어야 하는 상태. 완료 글은 게시물을 지우므로 재등록 대상이 아닙니다.
ACTIVE_STATUSES = frozenset({STATUS_OPEN, STATUS_CLOSED})


def is_active_status(status: str) -> bool:
    return status in ACTIVE_STATUSES


def accepts_joins(status: str) -> bool:
    return status == STATUS_OPEN


def toggle_recruit_status(status: str) -> str | None:
    """모집중 ↔ 모집마감. 완료처럼 토글할 수 없는 상태면 None."""
    if status == STATUS_OPEN:
        return STATUS_CLOSED
    if status == STATUS_CLOSED:
        return STATUS_OPEN
    return None


@dataclass
class PartyRequest:
    id: str  # 메시지 custom_id 등에 쓰는 고유 id (str(int(time.time()*1000)) 등)
    requester_id: int
    requester_name: str
    raid: str
    difficulty: str
    # 후보 일정: "YYYY-MM-DD HH:MM" 형식 문자열의 리스트 (최대 5개, 요청 시점 이후만 허용)
    candidate_slots: list[str]
    note: str = ""
    status: str = STATUS_OPEN  # 모집중 / 모집마감 / 완료
    skill_level: str = ""  # 숙련도: "숙련" / "반숙" / "트라이" (기존 데이터엔 없어서 기본값은 빈 문자열)
    # 어느 패널(예: "레이드" / "학원팟")에서 만들어진 요청인지. embed·버튼 문구에
    # "{category} 요청", "{category} 완료" 처럼 쓰입니다. 기존 데이터엔 없던 필드라
    # 기본값을 "레이드"로 둬서 예전 요청도 그대로 문제없이 불러와집니다.
    category: str = "레이드"
    requester_role: str = ""  # 요청자 역할: "딜러" / "서포터"
    requester_class: str = ""  # 요청자 직업: "버서커" / "바드" 등
    requester_character: str = ""  # 요청자 캐릭터명 (API 연동 시)
    requester_item_level: float | None = None  # 요청자 아이템 레벨 (API 연동 시)
    participant_ids: list[int] = field(default_factory=list)
    # 동참한 사람들의 역할/직업. key는 user_id를 문자열로 바꾼 값입니다 (JSON은 dict의 key로
    # 정수를 쓸 수 없어서 str로 저장합니다).
    participant_roles: dict[str, str] = field(default_factory=dict)
    participant_classes: dict[str, str] = field(default_factory=dict)
    participant_characters: dict[str, str] = field(default_factory=dict)
    participant_item_levels: dict[str, float] = field(default_factory=dict)
    channel_id: Optional[int] = None
    message_id: Optional[int] = None
    guild_id: Optional[int] = None
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    decided_by_id: Optional[int] = None  # 레이드 완료 처리한 사람(항상 공격대 생성자 본인)
    completed_at: Optional[str] = None  # 완료 버튼을 누른 시각 (ISO, KST)
    # 예전 버전(선생님 수락/거절 방식)에서 쓰던 필드입니다. 이미 저장된 데이터와의 호환을
    # 위해 필드 자체는 남겨뒀지만, 지금 코드에서는 더 이상 사용하지 않습니다.
    decided_slot: Optional[str] = None

    def role_counts(self) -> tuple[int, int]:
        """(딜러 인원수, 서포터 인원수)를 반환합니다. 요청자 본인도 포함합니다."""
        dealer = 0
        support = 0

        def _count(role: str) -> None:
            nonlocal dealer, support
            if role == "서포터":
                support += 1
            else:
                dealer += 1  # 역할이 비어있어도(과거 데이터) 일단 딜러로 집계

        _count(self.requester_role)
        for pid in self.participant_ids:
            _count(self.participant_roles.get(str(pid), ""))
        return dealer, support

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "PartyRequest":
        return PartyRequest(**d)


class RequestStore:
    """모든 레이드 요청을 담아두는 저장소. 봇 프로세스 내에서 싱글턴처럼 사용합니다."""

    def __init__(self) -> None:
        self._requests: dict[str, PartyRequest] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(DATA_FILE):
            return
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            for item in raw:
                req = PartyRequest.from_dict(item)
                self._requests[req.id] = req
        except (json.JSONDecodeError, TypeError, OSError):
            # 파일이 손상된 경우 무시하고 빈 상태로 시작 (기존 파일은 보존)
            pass

    def _save(self) -> None:
        # 저장 도중 봇이 죽어도 기존 파일이 깨지지 않도록 임시 파일에 쓴 뒤 교체합니다.
        os.makedirs(os.path.dirname(os.path.abspath(DATA_FILE)), exist_ok=True)
        tmp = f"{DATA_FILE}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump([r.to_dict() for r in self._requests.values()], f, ensure_ascii=False, indent=2)
        os.replace(tmp, DATA_FILE)

    def add(self, req: PartyRequest) -> None:
        self._requests[req.id] = req
        self._save()

    def get(self, request_id: str) -> Optional[PartyRequest]:
        return self._requests.get(request_id)

    def update(self, req: PartyRequest) -> None:
        self._requests[req.id] = req
        self._save()

    def remove(self, request_id: str) -> None:
        """잘못 만든 글을 지울 때. 기록 자체를 없앱니다."""
        if request_id in self._requests:
            del self._requests[request_id]
            self._save()

    def open_requests(self) -> list[PartyRequest]:
        """모집중·모집마감 요청을 반환합니다. (봇 재시작 시 영구 View 재등록용.
        참가/참가취소/수정/마감/완료 버튼이 계속 동작하려면 재등록이 필요합니다.)"""
        return [r for r in self._requests.values() if is_active_status(r.status)]

    def find_similar_open(
        self, raid: str, difficulty: str, guild_id: Optional[int], category: str = "레이드"
    ) -> list[PartyRequest]:
        """같은 카테고리(레이드/학원팟)·레이드+난이도로 아직 모집중인 요청들을 찾습니다.
        (참가 버튼 안내용. 모집마감 글은 새 참가를 받지 않으므로 넣지 않습니다.
        카테고리가 다르면 겉보기엔 같은 레이드명이라도 별개로 취급합니다.)"""
        return [
            r
            for r in self._requests.values()
            if r.raid == raid
            and r.difficulty == difficulty
            and r.status == STATUS_OPEN
            and r.category == category
            and (guild_id is None or r.guild_id == guild_id)
        ]


store = RequestStore()
