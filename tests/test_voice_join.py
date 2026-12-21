# tests/test_voice_join.py
# /입장 연결 확인, 실패 정리, 음성 핸드셰이크 중 자동 퇴장을 검증합니다.

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import bot as bot_mod
import config


TTS_CHANNEL_ID = config.TTS_CHANNEL_ID or 1584474905255346227
GUILD_ID = 101
VOICE_CHANNEL_ID = 202
USER_ID = 303


def _followup_text(interaction: MagicMock) -> str:
    if not interaction.followup.send.await_args:
        return ""
    args, kwargs = interaction.followup.send.await_args
    if args:
        return str(args[0])
    return str(kwargs.get("content", ""))


class VoiceJoinCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tts_channel_patch = patch.object(config, "TTS_CHANNEL_ID", TTS_CHANNEL_ID)
        self._tts_channel_patch.start()
        await bot_mod.tts_manager.stop(GUILD_ID)

        self.voice_channel = MagicMock()
        self.voice_channel.id = VOICE_CHANNEL_ID
        self.voice_channel.mention = f"<#{VOICE_CHANNEL_ID}>"
        self.voice_channel.connect = AsyncMock()
        self.voice_channel.members = []

        self.guild = MagicMock()
        self.guild.id = GUILD_ID
        self.guild.voice_client = None

        member = MagicMock(spec=discord.Member)
        member.voice = SimpleNamespace(channel=self.voice_channel)

        self.interaction = MagicMock()
        self.interaction.guild = self.guild
        self.interaction.channel_id = TTS_CHANNEL_ID
        self.interaction.user = member
        self.interaction.response.defer = AsyncMock()
        self.interaction.response.send_message = AsyncMock()
        self.interaction.response.is_done.return_value = True
        self.interaction.followup.send = AsyncMock()

    async def asyncTearDown(self) -> None:
        await bot_mod.tts_manager.stop(GUILD_ID)
        self._tts_channel_patch.stop()

    async def _run_join(self) -> None:
        try:
            await bot_mod.tts_join.callback(self.interaction)
        except Exception as exc:
            self.fail(f"/입장 처리 중 예외가 그대로 올라왔습니다: {type(exc).__name__}: {exc}")

    def _connected_client(self, *, connected: bool = True) -> MagicMock:
        voice_client = MagicMock()
        voice_client.channel = self.voice_channel
        voice_client.is_connected.return_value = connected
        voice_client.disconnect = AsyncMock()
        voice_client.move_to = AsyncMock()
        return voice_client

    async def test_join_replies_only_after_voice_client_is_connected(self) -> None:
        connected = self._connected_client(connected=True)

        async def _connect(*args, **kwargs) -> MagicMock:
            self.guild.voice_client = connected
            return connected

        self.voice_channel.connect.side_effect = _connect

        await self._run_join()

        self.voice_channel.connect.assert_awaited()
        timeout = self.voice_channel.connect.await_args.kwargs.get("timeout")
        self.assertEqual(timeout, 15.0)
        self.assertTrue(bot_mod.tts_manager.is_bound(GUILD_ID))
        self.assertIn("들어갔어요", _followup_text(self.interaction))

    async def test_join_timeout_disconnects_and_does_not_claim_joined(self) -> None:
        half_open = self._connected_client(connected=False)

        async def _connect(*args, **kwargs) -> MagicMock:
            self.guild.voice_client = half_open
            raise asyncio.TimeoutError()

        self.voice_channel.connect.side_effect = _connect

        await self._run_join()

        half_open.disconnect.assert_awaited()
        self.assertFalse(bot_mod.tts_manager.is_bound(GUILD_ID))
        text = _followup_text(self.interaction)
        self.assertTrue(text)
        self.assertNotIn("들어갔어요", text)
        self.interaction.followup.send.assert_awaited()
        self.assertTrue(self.interaction.followup.send.await_args.kwargs.get("ephemeral"))

    async def test_join_without_live_connection_cleans_up_and_reports_error(self) -> None:
        half_open = self._connected_client(connected=False)

        async def _connect(*args, **kwargs) -> MagicMock:
            self.guild.voice_client = half_open
            return half_open

        self.voice_channel.connect.side_effect = _connect

        await self._run_join()

        half_open.disconnect.assert_awaited()
        self.assertFalse(bot_mod.tts_manager.is_bound(GUILD_ID))
        text = _followup_text(self.interaction)
        self.assertTrue(text)
        self.assertNotIn("들어갔어요", text)

    async def test_stale_same_channel_client_reconnects_instead_of_faking_join(self) -> None:
        stale = self._connected_client(connected=False)
        live = self._connected_client(connected=True)
        self.guild.voice_client = stale

        async def _connect(*args, **kwargs) -> MagicMock:
            self.guild.voice_client = live
            return live

        async def _disconnect(*, force: bool = True) -> None:
            self.guild.voice_client = None

        stale.disconnect.side_effect = _disconnect
        self.voice_channel.connect.side_effect = _connect

        await self._run_join()

        stale.disconnect.assert_awaited()
        self.voice_channel.connect.assert_awaited()
        self.assertTrue(bot_mod.tts_manager.is_bound(GUILD_ID))
        self.assertIn("들어갔어요", _followup_text(self.interaction))


class VoiceHandshakeAutoLeaveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        await bot_mod.tts_manager.stop(GUILD_ID)
        self._previous_user = bot_mod.bot._connection.user
        bot_mod.bot._connection.user = SimpleNamespace(id=999)
        self.voice_channel = MagicMock()
        self.voice_channel.id = VOICE_CHANNEL_ID
        self.voice_channel.members = []

        self.guild = MagicMock()
        self.guild.id = GUILD_ID

        self.member = MagicMock()
        self.member.id = USER_ID
        self.member.bot = False
        self.member.guild = self.guild

        self.before = MagicMock()
        self.after = MagicMock()
        self.after.channel = self.voice_channel

    async def asyncTearDown(self) -> None:
        bot_mod.bot._connection.user = self._previous_user
        await bot_mod.tts_manager.stop(GUILD_ID)

    async def test_handshake_does_not_auto_leave_before_voice_is_connected(self) -> None:
        voice_client = MagicMock()
        voice_client.channel = self.voice_channel
        voice_client.is_connected.return_value = False
        voice_client.disconnect = AsyncMock()
        self.guild.voice_client = voice_client
        bot_mod.tts_manager.bind(GUILD_ID, TTS_CHANNEL_ID, VOICE_CHANNEL_ID)

        await bot_mod.on_voice_state_update(self.member, self.before, self.after)

        voice_client.disconnect.assert_not_awaited()
        self.assertTrue(bot_mod.tts_manager.is_bound(GUILD_ID))

    async def test_empty_channel_auto_leaves_after_voice_is_connected(self) -> None:
        voice_client = MagicMock()
        voice_client.channel = self.voice_channel
        voice_client.is_connected.return_value = True
        voice_client.disconnect = AsyncMock()
        self.guild.voice_client = voice_client
        bot_mod.tts_manager.bind(GUILD_ID, TTS_CHANNEL_ID, VOICE_CHANNEL_ID)

        await bot_mod.on_voice_state_update(self.member, self.before, self.after)

        voice_client.disconnect.assert_awaited()
        self.assertFalse(bot_mod.tts_manager.is_bound(GUILD_ID))


class DaveDependencyTests(unittest.TestCase):
    def test_davey_is_available_for_discord_voice(self) -> None:
        import davey
        import discord.voice_state as voice_state

        self.assertTrue(voice_state.has_dave)
        self.assertTrue(hasattr(davey, "DaveSession"))


if __name__ == "__main__":
    unittest.main()
