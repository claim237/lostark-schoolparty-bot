# ranking.py
# 완료된 파티만 모아서 누적 참여 순위를 만들고, 매주 수요일 10:00(KST)에 채널에 올립니다.

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, time, timedelta

import discord

import config
from store import DATA_FILE, PartyRequest, store

log = logging.getLogger("schoolparty-bot")

_STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(DATA_FILE)), "ranking_state.json")


def ranking_slot(now: datetime | None = None) -> str:
    """지금 기준으로 가장 최근 수요일 10:00(KST)의 날짜. 그 시각이 아직 안 됐으면 지난주."""
    now = now or datetime.now(config.KST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=config.KST)
    days_since_wed = (now.weekday() - 2) % 7
    slot = now.replace(hour=10, minute=0, second=0, microsecond=0) - timedelta(days=days_since_wed)
    if now < slot:
        slot -= timedelta(days=7)
    return slot.date().isoformat()


def tally(requests: list[PartyRequest]) -> tuple[dict[int, int], dict[int, str], int]:
    """완료된 요청만 센다. (참여 횟수, 아는 이름, 완료 파티 수).

    글을 만든 사람과 참가한 사람을 각각 1회로 치고, 같은 글에 두 번 들어 있으면 한 번만 센다.
    """
    counts: dict[int, int] = {}
    names: dict[int, str] = {}
    parties = 0
    for req in requests:
        if req.status != "완료":
            continue
        parties += 1
        seen: set[int] = set()
        people = [req.requester_id, *req.participant_ids]
        for uid in people:
            if uid in seen:
                continue
            seen.add(uid)
            counts[uid] = counts.get(uid, 0) + 1
        if req.requester_name:
            names[req.requester_id] = req.requester_name
    return counts, names, parties


def _load_slot() -> str | None:
    if not os.path.exists(_STATE_FILE):
        return None
    try:
        with open(_STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f).get("slot")
    except (json.JSONDecodeError, OSError):
        return None


def _save_slot(slot: str) -> None:
    os.makedirs(os.path.dirname(_STATE_FILE), exist_ok=True)
    tmp = f"{_STATE_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"slot": slot}, f)
    os.replace(tmp, _STATE_FILE)


async def _names_for(
    bot: discord.Client,
    guild: discord.Guild | None,
    counts: dict[int, int],
    known: dict[int, str],
) -> dict[int, str]:
    """서버 별명을 우선하고, 서버에 없으면 저장해 둔 이름, 그래도 없으면 계정 이름을 씁니다."""
    names: dict[int, str] = {}
    for uid in counts:
        member = guild.get_member(uid) if guild is not None else None
        if member is None and guild is not None:
            try:
                member = await guild.fetch_member(uid)
            except discord.HTTPException:
                member = None
        if member is not None:
            names[uid] = member.display_name
            continue
        if uid in known:
            names[uid] = known[uid]
            continue
        try:
            user = await bot.fetch_user(uid)
        except discord.HTTPException:
            names[uid] = "알 수 없음"
            continue
        names[uid] = user.display_name
    return names


def format_ranking(counts: dict[int, int], names: dict[int, str], parties: int, slot: str) -> str:
    year, month, day = slot.split("-")
    header = (
        f"🏆 완료 파티 누적 순위 ({int(month)}/{int(day)} 기준)\n"
        f"완료 버튼을 누른 파티만 집계해요. 완료된 파티 {parties}개."
    )
    if not counts:
        return header + "\n\n아직 완료된 파티가 없어요."
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    ordered = sorted(counts.items(), key=lambda item: (-item[1], names.get(item[0], "")))
    lines = []
    for index, (uid, count) in enumerate(ordered, start=1):
        mark = medals.get(index, f"{index}.")
        lines.append(f"{mark} {names.get(uid, '알 수 없음')} — {count}회")
    return header + "\n\n" + "\n".join(lines)


async def current_ranking_text(bot: discord.Client, guild: discord.Guild | None = None) -> str:
    """지금 시점의 누적 순위 문구. 슬래시 명령에서 바로 보여줄 때 씁니다."""
    counts, known, parties = tally(store.all_requests())
    names = await _names_for(bot, guild, counts, known)
    today = datetime.now(config.KST).date().isoformat()
    return format_ranking(counts, names, parties, today)


async def post_now(bot: discord.Client) -> str:
    """순위 채널에 지금 바로 올린다. 수요일 자동 게시 일정은 건드리지 않는다."""
    if not config.RANKING_CHANNEL_ID:
        raise RuntimeError("RANKING_CHANNEL_ID가 없어요.")
    counts, known, parties = tally(store.all_requests())
    channel = bot.get_channel(config.RANKING_CHANNEL_ID)
    if channel is None:
        channel = await bot.fetch_channel(config.RANKING_CHANNEL_ID)
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        raise RuntimeError("순위 채널에 글을 올릴 수 없어요.")
    names = await _names_for(bot, channel.guild, counts, known)
    today = datetime.now(config.KST).date().isoformat()
    await channel.send(format_ranking(counts, names, parties, today))
    return getattr(channel, "name", str(config.RANKING_CHANNEL_ID))


async def post_if_due(bot: discord.Client) -> bool:
    """이번 수요일 회차를 아직 안 올렸으면 올리고 True. 첫 실행은 올리지 않고 기준만 적어 둡니다."""
    if not config.RANKING_CHANNEL_ID:
        return False
    slot = ranking_slot()
    saved = _load_slot()
    if saved is None:
        _save_slot(slot)
        log.info("순위 게시 기준일을 %s로 잡아 뒀어요. 다음 수요일 10시에 처음 올라갑니다.", slot)
        return False
    if saved == slot:
        return False

    counts, known, parties = tally(store.all_requests())
    channel = bot.get_channel(config.RANKING_CHANNEL_ID)
    if channel is None:
        channel = await bot.fetch_channel(config.RANKING_CHANNEL_ID)
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        log.error("순위 채널 %s을 찾을 수 없거나 글을 올릴 수 없는 채널이에요.", config.RANKING_CHANNEL_ID)
        return False
    names = await _names_for(bot, channel.guild, counts, known)
    await channel.send(format_ranking(counts, names, parties, slot))
    _save_slot(slot)
    log.info("완료 파티 순위를 채널 %s에 올렸어요. (기준 %s)", config.RANKING_CHANNEL_ID, slot)
    return True
