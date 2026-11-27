# lostark_api.py
# 로스트아크 공식 Open API로 형제 캐릭터(원정대) 목록을 조회합니다.
# API 키는 절대 예외 메시지·로그·임베드에 넣지 않습니다.

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import aiohttp

import config

BASE_URL = "https://developer-lostark.game.onstove.com"
REQUEST_TIMEOUT_SEC = 10
CACHE_TTL_SEC = 5 * 60

# 캐릭터명: 공백 제거 후 2~12자, 한글·영문·숫자·_·- 만 허용
_NAME_RE = re.compile(r"^[가-힣a-zA-Z0-9_-]{2,12}$")


@dataclass(frozen=True)
class SiblingCharacter:
    server_name: str
    character_name: str
    character_class: str
    item_level: float  # ItemAvgLevel "1,635.83" 등을 파싱한 값


class LostArkApiError(Exception):
    """로스트아크 API 관련 사용자 안내용 예외의 부모."""

    @property
    def user_message(self) -> str:
        """디스코드 ephemeral 등에 그대로 보여줄 한국어 안내."""
        return str(self)


class LostArkNotConfigured(LostArkApiError):
    """API 키가 없거나 인증에 실패한 경우."""


class LostArkNotFound(LostArkApiError):
    """캐릭터를 찾을 수 없는 경우."""


class LostArkRateLimited(LostArkApiError):
    """API 요청 한도 초과."""


class LostArkUnavailable(LostArkApiError):
    """타임아웃·5xx 등 일시적 장애."""


class LostArkBadName(LostArkApiError):
    """캐릭터명 검증 실패."""


_cache: dict[str, tuple[float, list[SiblingCharacter]]] = {}
_cache_lock = asyncio.Lock()


def validate_character_name(name: str) -> str:
    """캐릭터명을 strip·검증한 뒤 정규화된 이름을 반환합니다."""
    cleaned = (name or "").strip()
    if not cleaned or not _NAME_RE.fullmatch(cleaned):
        raise LostArkBadName(
            "캐릭터명이 올바르지 않아요. 2~12자의 한글·영문·숫자·_·- 만 사용할 수 있어요."
        )
    return cleaned


def parse_item_level(raw: str | float | int | None) -> float | None:
    """ItemAvgLevel 문자열(쉼표 포함) 또는 숫자를 float로 파싱합니다."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip().replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_siblings(payload: object) -> list[SiblingCharacter]:
    """siblings API JSON을 SiblingCharacter 목록으로 변환합니다. 잘못된 항목은 건너뜁니다."""
    if not isinstance(payload, list):
        return []
    out: list[SiblingCharacter] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("CharacterName") or "").strip()
        klass = str(item.get("CharacterClassName") or "").strip()
        server = str(item.get("ServerName") or "").strip() or "?"
        ilvl = parse_item_level(item.get("ItemAvgLevel"))
        if ilvl is None:
            ilvl = parse_item_level(item.get("ItemMaxLevel"))
        if not name or not klass or ilvl is None:
            continue
        out.append(
            SiblingCharacter(
                server_name=server,
                character_name=name,
                character_class=klass,
                item_level=ilvl,
            )
        )
    out.sort(key=lambda c: c.item_level, reverse=True)
    return out


def _parse_profile_as_sibling(payload: object, fallback_name: str) -> list[SiblingCharacter]:
    """armories profiles 응답을 siblings 한 명 분으로 변환합니다."""
    if not isinstance(payload, dict):
        return []
    return parse_siblings(
        [
            {
                "ServerName": payload.get("ServerName"),
                "CharacterName": payload.get("CharacterName") or fallback_name,
                "CharacterClassName": payload.get("CharacterClassName"),
                "ItemAvgLevel": payload.get("ItemAvgLevel"),
                "ItemMaxLevel": payload.get("ItemMaxLevel"),
            }
        ]
    )


def _auth_headers() -> dict[str, str]:
    key = config.LOSTARK_API_KEY
    if not key:
        raise LostArkNotConfigured(
            "캐릭터 연동 기능이 비활성화되어 있어요. "
            "관리자가 .env에 LOSTARK_API_KEY를 설정하면 사용할 수 있어요."
        )
    return {
        "authorization": f"bearer {key}",
        "accept": "application/json",
    }


def _raise_for_status(status: int) -> None:
    if status in (401, 403):
        raise LostArkNotConfigured(
            "로스트아크 API 인증에 실패했어요. "
            "관리자에게 LOSTARK_API_KEY 설정을 확인해 달라고 해주세요."
        )
    if status == 404:
        raise LostArkNotFound("해당 캐릭터를 찾을 수 없어요. 캐릭터명을 확인해주세요.")
    if status == 429:
        raise LostArkRateLimited(
            "로스트아크 API 요청이 너무 많아요. 잠시 후 다시 시도해주세요."
        )
    if status >= 500:
        raise LostArkUnavailable(
            "로스트아크 API에 일시적으로 연결할 수 없어요. 잠시 후 다시 시도해주세요."
        )
    if status >= 400:
        raise LostArkUnavailable(
            "로스트아크 API 요청에 실패했어요. 잠시 후 다시 시도해주세요."
        )


async def _get_json(session: aiohttp.ClientSession, path: str) -> Any:
    url = f"{BASE_URL}{path}"
    try:
        async with session.get(url, headers=_auth_headers()) as resp:
            if resp.status != 200:
                _raise_for_status(resp.status)
                # 위가 안 올리면 비정상 상태
                raise LostArkUnavailable(
                    "로스트아크 API 요청에 실패했어요. 잠시 후 다시 시도해주세요."
                )
            return await resp.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        raise LostArkUnavailable(
            "로스트아크 API에 일시적으로 연결할 수 없어요. 잠시 후 다시 시도해주세요."
        ) from e


async def fetch_siblings(name: str) -> list[SiblingCharacter]:
    """캐릭터명으로 형제(원정대) 캐릭터 목록을 조회합니다. 결과는 TTL 캐시됩니다."""
    validated = validate_character_name(name)
    cache_key = validated.casefold()

    async with _cache_lock:
        cached = _cache.get(cache_key)
        if cached is not None:
            expires_at, siblings = cached
            if time.monotonic() < expires_at:
                return list(siblings)

    encoded = quote(validated, safe="")
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SEC)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        try:
            payload = await _get_json(session, f"/characters/{encoded}/siblings")
        except LostArkNotFound:
            payload = None

        siblings = parse_siblings(payload) if payload is not None else []

        # siblings가 비었거나 필수 필드가 없으면 profiles로 보강
        if not siblings:
            try:
                profile = await _get_json(
                    session, f"/armories/characters/{encoded}/profiles"
                )
                siblings = _parse_profile_as_sibling(profile, validated)
            except LostArkNotFound:
                siblings = []

        if not siblings:
            raise LostArkNotFound("해당 캐릭터를 찾을 수 없어요. 캐릭터명을 확인해주세요.")

    async with _cache_lock:
        _cache[cache_key] = (time.monotonic() + CACHE_TTL_SEC, list(siblings))
    return siblings


def clear_cache() -> None:
    """테스트용: 인메모리 캐시를 비웁니다."""
    _cache.clear()
