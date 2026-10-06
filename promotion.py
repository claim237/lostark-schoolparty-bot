# promotion.py
# 온보딩으로 '신입 길드원' 역할을 받은 사람이 서버에 들어온 지 정해진 일수가 지나면
# '신입 길드원'을 빼고 '길드원'을 붙여줍니다. bot.py에서 한 시간마다 한 번 돌립니다.
#
# 필요한 설정 (디스코드 쪽)
# - 개발자 포털 Bot 탭에서 Server Members Intent 켜기 (안 켜면 봇이 아예 안 켜집니다)
# - 봇 역할에 '역할 관리' 권한
# - 서버 역할 목록에서 봇 역할이 '신입 길드원'과 '길드원'보다 위에 있을 것

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import discord

import config

log = logging.getLogger("schoolparty-bot")


async def promote_due_members(bot: discord.Client) -> int:
    """기간이 지난 신입 길드원을 길드원으로 바꾸고, 바꾼 인원 수를 돌려줍니다."""
    if config.NEWBIE_PROMOTE_DAYS <= 0:
        return 0

    cutoff = datetime.now(timezone.utc) - timedelta(days=config.NEWBIE_PROMOTE_DAYS)
    promoted = 0

    for guild in bot.guilds:
        newbie = discord.utils.get(guild.roles, name=config.NEWBIE_ROLE_NAME)
        member_role = discord.utils.get(guild.roles, name=config.MEMBER_ROLE_NAME)
        if newbie is None or member_role is None:
            continue

        for member in list(newbie.members):
            if member.bot or member.joined_at is None or member.joined_at > cutoff:
                continue
            try:
                if member_role not in member.roles:
                    await member.add_roles(member_role, reason=f"입장 {config.NEWBIE_PROMOTE_DAYS}일 경과, 길드원 전환")
                await member.remove_roles(newbie, reason=f"입장 {config.NEWBIE_PROMOTE_DAYS}일 경과, 길드원 전환")
            except discord.Forbidden:
                log.error(
                    "역할을 바꿀 권한이 없어요. 봇 역할에 '역할 관리' 권한이 있는지, "
                    "봇 역할이 '%s'·'%s'보다 위에 있는지 확인해주세요.",
                    config.NEWBIE_ROLE_NAME,
                    config.MEMBER_ROLE_NAME,
                )
                break
            except discord.HTTPException:
                log.exception("%s 역할 변경에 실패했어요.", member)
                continue
            promoted += 1
            log.info("%s (%s) 님을 길드원으로 바꿨어요.", member.display_name, member.id)

    return promoted
