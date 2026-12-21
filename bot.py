# bot.py
# 봇의 진입점(entry point)입니다. `python bot.py`로 실행합니다.

from __future__ import annotations

import asyncio
import logging

import discord

from discord import app_commands
from discord.ext import commands, tasks

import config
import embeds
import promotion
from store import store
from tts import (
    VOICES,
    TtsManager,
    play_ffmpeg,
    sanitize_tts_text,
    should_skip_tts_source,
    tts_channel_lock_message,
    tts_prefs,
    voice_label,
)
from user_characters import user_characters
from views import PanelView, RequestView, ensure_raid_tags, refresh_request_message

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s")
log = logging.getLogger("schoolparty-bot")

# 신입 길드원 자동 전환 때문에 멤버 목록(Server Members Intent)이 필요합니다.
# 개발자 포털 Bot 탭에서 Server Members Intent를 켜두지 않으면 봇이 시작되지 않아요.
# TTS 자동 읽기 때문에 Message Content Intent도 필요합니다.
# 개발자 포털 Bot 탭에서 Message Content Intent를 켜두지 않으면 채팅 내용을 읽을 수 없어요.
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)


async def _play_guild_audio(guild_id: int, path: str) -> None:
    guild = bot.get_guild(guild_id)
    voice_client = guild.voice_client if guild is not None else None
    if voice_client is None or not voice_client.is_connected():
        return
    await play_ffmpeg(voice_client, path)


async def _stop_guild_audio(guild_id: int) -> None:
    guild = bot.get_guild(guild_id)
    voice_client = guild.voice_client if guild is not None else None
    if voice_client is not None and voice_client.is_playing():
        voice_client.stop()


tts_manager = TtsManager(play_fn=_play_guild_audio, stop_play_fn=_stop_guild_audio)

VOICE_CONNECT_TIMEOUT = 15.0
VOICE_JOIN_FAILED = "음성 채널에 들어가지 못했어요. 잠시 뒤 다시 시도해주세요."
VOICE_JOIN_TIMEOUT = "음성 채널 연결이 시간 초과됐어요. 잠시 뒤 /입장 을 다시 실행해주세요."


async def _force_disconnect_voice(guild: discord.Guild) -> None:
    voice_client = guild.voice_client
    if voice_client is None:
        return
    try:
        await voice_client.disconnect(force=True)
    except Exception:
        log.exception("음성 연결 정리에 실패했습니다.")


async def _ensure_guild_voice(guild: discord.Guild, voice_channel: discord.abc.Connectable) -> None:
    current = guild.voice_client
    if current is not None and current.is_connected():
        if current.channel != voice_channel:
            await current.move_to(voice_channel, timeout=VOICE_CONNECT_TIMEOUT)
    else:
        if current is not None:
            await current.disconnect(force=True)
        await voice_channel.connect(timeout=VOICE_CONNECT_TIMEOUT)
    voice_client = guild.voice_client
    if voice_client is None or not voice_client.is_connected():
        raise discord.ClientException("음성 채널 연결이 완료되지 않았습니다.")


@bot.event
async def on_ready() -> None:
    # 봇이 재시작되어도 기존에 올라가 있던 패널/요청 메시지의 버튼이 계속 동작하도록
    # 영구(persistent) View를 다시 등록해줍니다. 패널은 "레이드"/"학원팟" 두 종류가 있어서
    # 둘 다 등록해줘야 재시작 후에도 버튼이 살아있습니다.
    bot.add_view(PanelView(category="레이드"))
    bot.add_view(PanelView(category="학원팟"))
    for req in store.open_requests():
        bot.add_view(RequestView(req.id, category=req.category, status=req.status))
        # 이미 올라가 있는 모집글에도 수정/마감 버튼과 모집마감 상태가 보이도록 메시지를 갱신합니다.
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

    if not newbie_promotion.is_running():
        newbie_promotion.start()

    log.info("%s (id: %s) 로 로그인했습니다.", bot.user, bot.user.id if bot.user else "?")


@bot.event
async def on_message(message: discord.Message) -> None:
    await _maybe_enqueue_tts(message)
    await bot.process_commands(message)


@bot.event
async def on_voice_state_update(
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
) -> None:
    guild = member.guild
    voice_client = guild.voice_client
    if bot.user is not None and member.id == bot.user.id:
        if after.channel is None:
            await tts_manager.stop(guild.id)
        elif tts_manager.is_bound(guild.id):
            tts_manager.update_voice_channel(guild.id, after.channel.id)
        return
    if voice_client is None or voice_client.channel is None or not voice_client.is_connected():
        return
    humans = [m for m in voice_client.channel.members if not m.bot]
    if humans:
        return
    await tts_manager.stop(guild.id)
    if voice_client.is_connected():
        await voice_client.disconnect(force=True)


async def _maybe_enqueue_tts(message: discord.Message) -> None:
    if message.guild is None:
        return
    if should_skip_tts_source(
        is_dm=False,
        author_is_bot=bool(message.author.bot),
        is_webhook=message.webhook_id is not None,
        content=message.content or "",
    ):
        return
    voice_client = message.guild.voice_client
    if voice_client is None or not voice_client.is_connected():
        return
    if not tts_manager.is_readable_channel(message.guild.id, message.channel.id):
        return
    text = sanitize_tts_text(message.clean_content or "")
    if not text:
        return
    await tts_manager.enqueue(message.guild.id, text, message.author.id)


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


@bot.tree.command(
    name="캐릭터등록해제",
    description="저장해 둔 내 대표 캐릭터 등록을 해제합니다. (본인 데이터만)",
)
async def clear_saved_character(interaction: discord.Interaction) -> None:
    removed = user_characters.delete(interaction.user.id)
    if removed:
        await interaction.response.send_message(
            "대표 캐릭터 등록을 해제했어요. 다음에 모집/참가할 때 다시 입력하게 됩니다.",
            ephemeral=True,
        )
    else:
        await interaction.response.send_message(
            "저장된 대표 캐릭터가 없어요.",
            ephemeral=True,
        )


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


@bot.tree.command(name="목소리", description="TTS로 읽을 때 쓸 내 목소리를 고릅니다.")
@app_commands.describe(목소리="채팅을 읽을 목소리")
@app_commands.choices(
    목소리=[
        app_commands.Choice(name=voice.label, value=voice.id) for voice in VOICES.values()
    ]
)
async def choose_voice(interaction: discord.Interaction, 목소리: app_commands.Choice[str]) -> None:
    lock_message = tts_channel_lock_message(interaction.channel_id, config.TTS_CHANNEL_ID)
    if lock_message:
        await interaction.response.send_message(lock_message, ephemeral=True)
        return
    saved = tts_prefs.set(interaction.user.id, 목소리.value)
    await interaction.response.send_message(
        f"목소리를 {voice_label(saved)} 로 저장했어요.",
        ephemeral=True,
    )


@bot.tree.command(name="입장", description="내가 있는 음성 채널에 들어가 채팅을 읽습니다.")
async def tts_join(interaction: discord.Interaction) -> None:
    if interaction.guild is None or interaction.channel_id is None:
        await interaction.response.send_message("서버 안에서만 쓸 수 있어요.", ephemeral=True)
        return
    lock_message = tts_channel_lock_message(interaction.channel_id, config.TTS_CHANNEL_ID)
    if lock_message:
        await interaction.response.send_message(lock_message, ephemeral=True)
        return
    member = interaction.user
    voice_channel = member.voice.channel if isinstance(member, discord.Member) and member.voice else None
    if voice_channel is None:
        await interaction.response.send_message(
            "먼저 음성 채널에 들어가 주세요. 들어간 다음 /입장 을 다시 실행하면 됩니다.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    try:
        await _ensure_guild_voice(interaction.guild, voice_channel)
    except discord.Forbidden:
        await _force_disconnect_voice(interaction.guild)
        await interaction.followup.send(
            "음성 채널에 들어갈 권한이 없어요. 봇에게 연결·말하기 권한을 주세요.",
            ephemeral=True,
        )
        return
    except asyncio.TimeoutError:
        log.exception("음성 채널 입장 시간이 초과됐습니다.")
        await _force_disconnect_voice(interaction.guild)
        await interaction.followup.send(VOICE_JOIN_TIMEOUT, ephemeral=True)
        return
    except Exception:
        log.exception("음성 채널 입장에 실패했습니다.")
        await _force_disconnect_voice(interaction.guild)
        await interaction.followup.send(VOICE_JOIN_FAILED, ephemeral=True)
        return

    tts_manager.bind(interaction.guild.id, interaction.channel_id, voice_channel.id)
    if config.TTS_CHANNEL_ID:
        spoken = f"{voice_channel.mention} 에 들어갔어요. <#{config.TTS_CHANNEL_ID}> 채널 채팅만 읽을게요."
    else:
        spoken = f"{voice_channel.mention} 에 들어갔어요. 이 채널과 음성 채널 채팅을 읽을게요."
    await interaction.followup.send(spoken, ephemeral=True)


@bot.tree.command(name="퇴장", description="음성 채널에서 나가고 TTS 읽기를 멈춥니다.")
async def tts_leave(interaction: discord.Interaction) -> None:
    if interaction.guild is None:
        await interaction.response.send_message("서버 안에서만 쓸 수 있어요.", ephemeral=True)
        return
    lock_message = tts_channel_lock_message(interaction.channel_id, config.TTS_CHANNEL_ID)
    if lock_message:
        await interaction.response.send_message(lock_message, ephemeral=True)
        return
    await tts_manager.stop(interaction.guild.id)
    voice_client = interaction.guild.voice_client
    if voice_client is not None:
        await voice_client.disconnect(force=True)
        await interaction.response.send_message("음성 채널에서 나왔어요. 읽기 대기열도 비웠어요.", ephemeral=True)
        return
    await interaction.response.send_message("지금은 음성 채널에 들어가 있지 않아요.", ephemeral=True)


def main() -> None:
    if not config.DISCORD_TOKEN:
        raise SystemExit(
            "DISCORD_TOKEN이 설정되지 않았어요. .env 파일을 만들고 DISCORD_TOKEN=값을 채워주세요 "
            "(.env.example 참고)."
        )
    bot.run(config.DISCORD_TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
