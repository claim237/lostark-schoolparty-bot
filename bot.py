# bot.py
# 봇의 진입점(entry point)입니다. `python bot.py`로 실행합니다.

from __future__ import annotations

import logging

import discord
from datetime import time

from discord import app_commands
from discord.ext import commands, tasks

import config
import embeds
import promotion
import ranking
from store import store
from views import PanelView, RequestView, ensure_raid_tags, refresh_request_message

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s")
log = logging.getLogger("schoolparty-bot")

# 신입 길드원 자동 전환 때문에 멤버 목록(Server Members Intent)이 필요합니다.
# 개발자 포털 Bot 탭에서 Server Members Intent를 켜두지 않으면 봇이 시작되지 않아요.
# 메시지 내용 intent는 여전히 필요 없습니다.
intents = discord.Intents.default()
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_ready() -> None:
    # 봇이 재시작되어도 기존에 올라가 있던 패널/요청 메시지의 버튼이 계속 동작하도록
    # 영구(persistent) View를 다시 등록해줍니다. 패널은 "레이드"/"학원팟" 두 종류가 있어서
    # 둘 다 등록해줘야 재시작 후에도 버튼이 살아있습니다.
    bot.add_view(PanelView(category="레이드"))
    bot.add_view(PanelView(category="학원팟"))
    for req in store.open_requests():
        bot.add_view(RequestView(req.id, category=req.category))
        # 이미 올라가 있는 모집글에도 새로 넣은 삭제 버튼이 보이도록 메시지를 갱신합니다.
        await refresh_request_message(bot, req)

    # REQUEST_CHANNEL_ID가 포럼 채널이면, 레이드 이름으로 된 태그가 다 있는지 미리 확인해서
    # 없는 게 있으면 자동으로 만들어둡니다. (봇에 '채널 관리' 권한이 있어야 동작해요.)
    if config.REQUEST_CHANNEL_ID:
        target = bot.get_channel(config.REQUEST_CHANNEL_ID)
        if isinstance(target, discord.ForumChannel):
            await ensure_raid_tags(target)

    try:
        synced = await bot.tree.sync()
        log.info("슬래시 커맨드 %d개 동기화 완료", len(synced))
    except discord.HTTPException:
        log.exception("슬래시 커맨드 동기화에 실패했어요.")

    if not weekly_ranking.is_running():
        weekly_ranking.start()
    if not newbie_promotion.is_running():
        newbie_promotion.start()

    log.info("%s (id: %s) 로 로그인했습니다.", bot.user, bot.user.id if bot.user else "?")


@tasks.loop(time=time(10, 0, tzinfo=config.KST))
async def weekly_ranking() -> None:
    try:
        await ranking.post_if_due(bot)
    except Exception:
        log.exception("완료 파티 순위를 올리지 못했어요.")


@weekly_ranking.before_loop
async def before_weekly_ranking() -> None:
    await bot.wait_until_ready()


@tasks.loop(hours=1)
async def newbie_promotion() -> None:
    try:
        count = await promotion.promote_due_members(bot)
        if count:
            log.info("신입 길드원 %d명을 길드원으로 바꿨어요.", count)
    except Exception:
        log.exception("신입 길드원 자동 전환에 실패했어요.")


@newbie_promotion.before_loop
async def before_newbie_promotion() -> None:
    await bot.wait_until_ready()


async def _post_panel_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    if isinstance(error, app_commands.MissingPermissions):
        message = "이 명령어는 '서버 관리' 권한이 있는 사람만 사용할 수 있어요."
    else:
        log.exception("패널 명령 처리 중 오류", exc_info=error)
        message = "알 수 없는 오류가 발생했어요. 콘솔 로그를 확인해주세요."

    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


@bot.tree.command(name="레이드패널", description="[관리자] 레이드 요청 패널을 이 채널에 올립니다.")
@app_commands.checks.has_permissions(manage_guild=True)
async def post_panel(interaction: discord.Interaction) -> None:
    category = "레이드"
    await interaction.response.send_message(
        embed=embeds.panel_embed(category=category), view=PanelView(category=category)
    )


@post_panel.error
async def post_panel_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    await _post_panel_error(interaction, error)


@bot.tree.command(name="학원팟패널", description="[관리자] 학원팟 요청 패널을 이 채널에 올립니다.")
@app_commands.checks.has_permissions(manage_guild=True)
async def post_school_panel(interaction: discord.Interaction) -> None:
    category = "학원팟"
    await interaction.response.send_message(
        embed=embeds.panel_embed(category=category), view=PanelView(category=category)
    )


@post_school_panel.error
async def post_school_panel_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    await _post_panel_error(interaction, error)


@bot.tree.command(name="순위", description="완료된 파티 누적 순위를 지금 확인합니다. 본인에게만 보여요.")
async def show_ranking(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        text = await ranking.current_ranking_text(bot, interaction.guild)
    except Exception:
        log.exception("순위 조회에 실패했어요.")
        await interaction.followup.send("순위를 불러오지 못했어요. 잠시 뒤 다시 시도해주세요.", ephemeral=True)
        return
    # 디스코드 메시지 한도는 2000자입니다.
    if len(text) > 1900:
        text = text[:1900] + "\n…(이하 생략)"
    await interaction.followup.send(text, ephemeral=True)


@bot.tree.command(name="순위게시", description="[관리자] 완료 파티 순위를 순위 채널에 지금 올립니다.")
@app_commands.checks.has_permissions(manage_guild=True)
async def publish_ranking(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        channel_name = await ranking.post_now(bot)
    except Exception:
        log.exception("순위 게시에 실패했어요.")
        await interaction.followup.send("순위 채널에 올리지 못했어요. 봇이 그 채널에 글을 쓸 수 있는지 확인해주세요.", ephemeral=True)
        return
    await interaction.followup.send(f"#{channel_name}에 순위를 올렸어요.", ephemeral=True)


@publish_ranking.error
async def publish_ranking_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    await _post_panel_error(interaction, error)


@bot.tree.command(name="신입전환", description="[관리자] 신입 길드원 자동 전환을 테스트합니다. 기본은 미리보기만 해요.")
@app_commands.describe(
    대상="이 사람만 기간과 상관없이 바로 길드원으로 바꿉니다.",
    실행="대상 없이 True로 하면, 기간이 지난 신입 길드원을 지금 실제로 전부 바꿉니다.",
)
@app_commands.checks.has_permissions(manage_guild=True)
async def test_promotion(
    interaction: discord.Interaction,
    대상: discord.Member | None = None,
    실행: bool = False,
) -> None:
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild
    if guild is None:
        await interaction.followup.send("서버 안에서만 쓸 수 있어요.", ephemeral=True)
        return

    newbie, member_role = promotion.get_roles(guild)
    if newbie is None or member_role is None:
        await interaction.followup.send(
            f"서버에서 '{config.NEWBIE_ROLE_NAME}' 또는 '{config.MEMBER_ROLE_NAME}' 역할을 찾지 못했어요. "
            "역할 이름이 정확히 같은지 확인해주세요.",
            ephemeral=True,
        )
        return

    # 1) 특정 한 명만 바로 전환 (테스트 계정용)
    if 대상 is not None:
        if newbie not in 대상.roles:
            await interaction.followup.send(
                f"{대상.display_name} 님은 '{config.NEWBIE_ROLE_NAME}' 역할이 없어요.", ephemeral=True
            )
            return
        try:
            await promotion.promote_member(대상, f"/신입전환 테스트 ({interaction.user})", bot)
        except discord.Forbidden:
            await interaction.followup.send(promotion.PERMISSION_HINT, ephemeral=True)
            return
        await interaction.followup.send(f"{대상.display_name} 님을 길드원으로 바꿨어요.", ephemeral=True)
        return

    due = promotion.due_members(guild)
    days = config.NEWBIE_PROMOTE_DAYS

    # 2) 미리보기 (기본값): 아무것도 바꾸지 않고 명단만 보여줍니다.
    if not 실행:
        if not due:
            text = f"입장 {days}일이 지난 신입 길드원이 없어요. (신입 길드원 총 {len(newbie.members)}명)"
        else:
            names = "\n".join(f"- {m.display_name} (입장 {m.joined_at.astimezone(config.KST):%m/%d})" for m in due)
            text = f"지금 돌리면 {len(due)}명이 길드원으로 바뀌어요. (기준 {days}일)\n{names}"
        if len(text) > 1900:
            text = text[:1900] + "\n…(이하 생략)"
        await interaction.followup.send(text + "\n\n실제로 바꾸려면 `실행:True`를 붙여주세요.", ephemeral=True)
        return

    # 3) 실행: 한 시간마다 도는 자동 전환을 지금 한 번 돌립니다.
    count = await promotion.promote_due_members(bot)
    await interaction.followup.send(f"{count}명을 길드원으로 바꿨어요. (기준 {days}일)", ephemeral=True)


@test_promotion.error
async def test_promotion_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    await _post_panel_error(interaction, error)


def main() -> None:
    if not config.DISCORD_TOKEN:
        raise SystemExit(
            "DISCORD_TOKEN이 설정되지 않았어요. .env 파일을 만들고 DISCORD_TOKEN=값을 채워주세요 "
            "(.env.example 참고)."
        )
    bot.run(config.DISCORD_TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
