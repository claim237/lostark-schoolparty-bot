from __future__ import annotations

from datetime import datetime

import discord

import config
from store import PartyRequest, store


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
    _, month, day = slot.split("-")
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
