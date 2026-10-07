# promotion.py
# 온보딩으로 '신입 길드원' 역할을 받은 사람이 서버에 들어온 지 정해진 일수가 지나면
# '신입 길드원'을 빼고 '길드원'을 붙여줍니다. bot.py에서 한 시간마다 한 번 돌립니다.
# 테스트용으로 관리자 명령 /신입전환 도 이 파일의 함수를 씁니다.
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

PERMISSION_HINT = (
    "역할을 바꿀 권한이 없어요. 봇 역할에 '역할 관리' 권한이 있는지, "
    f"봇 역할이 '{config.NEWBIE_ROLE_NAME}'·'{config.MEMBER_ROLE_NAME}'보다 위에 있는지 확인해주세요."
)


def get_roles(guild: discord.Guild) -> tuple[discord.Role | None, discord.Role | None]:
    """(신입 길드원 역할, 길드원 역할). 서버에 없으면 None."""
    newbie = discord.utils.get(guild.roles, name=config.NEWBIE_ROLE_NAME)
    member_role = discord.utils.get(guild.roles, name=config.MEMBER_ROLE_NAME)
    return newbie, member_role


def due_members(guild: discord.Guild, days: int | None = None) -> list[discord.Member]:
    """신입 길드원 중 입장한 지 days일이 지난 사람들. days를 안 주면 설정값을 씁니다."""
    days = config.NEWBIE_PROMOTE_DAYS if days is None else days
    newbie, member_role = get_roles(guild)
    if newbie is None or member_role is None:
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return [
        m for m in newbie.members
        if not m.bot and m.joined_at is not None and m.joined_at <= cutoff
    ]


async def announce_promotion(bot: discord.Client, member: discord.Member) -> None:
    """승급 알림을 지정 채널에 한 줄 올립니다. 채널이 없거나 권한이 없으면 로그만 남깁니다."""
    if not config.PROMOTION_CHANNEL_ID:
        return
    channel = bot.get_channel(config.PROMOTION_CHANNEL_ID)
    if channel is None:
        try:
            channel = await bot.fetch_channel(config.PROMOTION_CHANNEL_ID)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            log.warning("승급 알림 채널(%s)을 찾지 못했어요.", config.PROMOTION_CHANNEL_ID)
            return
    if not isinstance(channel, discord.abc.Messageable):
        log.warning("승급 알림 채널(%s)에 글을 쓸 수 없어요.", config.PROMOTION_CHANNEL_ID)
        return
    text = f"{member.mention}님이 신입 길드원에서 길드원으로 승급했어요."
    try:
        await channel.send(text)
    except discord.Forbidden:
        log.error("승급 알림 채널에 글을 쓸 권한이 없어요. 봇에게 해당 채널 쓰기 권한을 주세요.")
    except discord.HTTPException:
        log.exception("승급 알림을 올리지 못했어요.")


async def promote_member(member: discord.Member, reason: str, bot: discord.Client | None = None) -> None:
    """한 명을 신입 길드원에서 길드원으로 바꿉니다. 권한이 없으면 discord.Forbidden이 납니다."""
    newbie, member_role = get_roles(member.guild)
    if newbie is None or member_role is None:
        raise LookupError("역할을 찾지 못했어요.")
    if member_role not in member.roles:
        await member.add_roles(member_role, reason=reason)
    if newbie in member.roles:
        await member.remove_roles(newbie, reason=reason)
    log.info("%s (%s) 님을 길드원으로 바꿨어요. (%s)", member.display_name, member.id, reason)
    if bot is not None:
        await announce_promotion(bot, member)


async def promote_due_members(bot: discord.Client) -> int:
    """기간이 지난 신입 길드원을 길드원으로 바꾸고, 바꾼 인원 수를 돌려줍니다."""
    if config.NEWBIE_PROMOTE_DAYS <= 0:
        return 0

    reason = f"입장 {config.NEWBIE_PROMOTE_DAYS}일 경과, 길드원 전환"
    promoted = 0
    for guild in bot.guilds:
        for member in due_members(guild):
            try:
                await promote_member(member, reason, bot)
            except discord.Forbidden:
                log.error(PERMISSION_HINT)
                break
            except discord.HTTPException:
                log.exception("%s 역할 변경에 실패했어요.", member)
                continue
            promoted += 1
    return promoted
