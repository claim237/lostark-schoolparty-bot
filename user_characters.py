# user_characters.py
# Discord 사용자별 대표 캐릭터명(원정대 조회에 쓰는 이름)만 저장합니다.
# 아이템 레벨·직업 등은 저장하지 않고, 매번 API에서 최신값을 가져옵니다.

from __future__ import annotations

import json
import os
from typing import Optional

from store import DATA_FILE

# requests.json 과 같은 디렉터리(/data)에 둡니다.
USER_CHARACTERS_FILE = os.environ.get(
    "USER_CHARACTERS_FILE",
    os.path.join(os.path.dirname(os.path.abspath(DATA_FILE)), "user_characters.json"),
)


class UserCharacterStore:
    """user_id(str) -> 캐릭터명. 본인 데이터만 get/set/delete 하도록 호출부가 user_id를 넘깁니다."""

    def __init__(self, path: str | None = None) -> None:
        self._path = path or USER_CHARACTERS_FILE
        self._by_user: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                return
            cleaned: dict[str, str] = {}
            for key, value in raw.items():
                uid = str(key).strip()
                name = str(value).strip() if value is not None else ""
                if uid and name:
                    cleaned[uid] = name
            self._by_user = cleaned
        except (json.JSONDecodeError, TypeError, OSError):
            # 손상 시 빈 상태로 시작. 원본 파일은 건드리지 않음.
            pass

    def _save(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self._path)), exist_ok=True)
        tmp = f"{self._path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._by_user, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._path)

    def get(self, user_id: int) -> Optional[str]:
        name = self._by_user.get(str(user_id))
        return name if name else None

    def set(self, user_id: int, character_name: str) -> None:
        name = (character_name or "").strip()
        if not name:
            return
        self._by_user[str(user_id)] = name
        self._save()

    def delete(self, user_id: int) -> bool:
        key = str(user_id)
        if key not in self._by_user:
            return False
        del self._by_user[key]
        self._save()
        return True


user_characters = UserCharacterStore()
