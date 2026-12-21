# tests/test_tts.py
# TTS 문장 다듬기, 목소리 저장, 합성 대체, 채널 필터, 큐/퇴장 정리를 검증합니다.

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import AsyncMock

from tts import (
    DEFAULT_VOICE_ID,
    VOICES,
    GuildTtsSession,
    TtsManager,
    TtsPrefStore,
    readable_channel_ids,
    sanitize_tts_text,
    should_skip_tts_source,
    synthesize_to_file,
    tts_channel_lock_message,
    voice_label,
)


class SanitizeTests(unittest.TestCase):
    def test_skips_bots_webhooks_dms_empty_and_commands(self) -> None:
        self.assertTrue(
            should_skip_tts_source(is_dm=True, author_is_bot=False, is_webhook=False, content="안녕")
        )
        self.assertTrue(
            should_skip_tts_source(is_dm=False, author_is_bot=True, is_webhook=False, content="안녕")
        )
        self.assertTrue(
            should_skip_tts_source(is_dm=False, author_is_bot=False, is_webhook=True, content="안녕")
        )
        self.assertTrue(
            should_skip_tts_source(is_dm=False, author_is_bot=False, is_webhook=False, content="   ")
        )
        for prefix in ("!", "/", ";", "."):
            self.assertTrue(
                should_skip_tts_source(
                    is_dm=False,
                    author_is_bot=False,
                    is_webhook=False,
                    content=f"{prefix}도움말",
                )
            )
        self.assertFalse(
            should_skip_tts_source(is_dm=False, author_is_bot=False, is_webhook=False, content="레이드 가자")
        )

    def test_replaces_urls_code_and_custom_emoji(self) -> None:
        text = sanitize_tts_text(
            "봐 https://example.com/a 그리고 <:wave:123> 랑 <a:spin:9>\n```print(1)``` 끝"
        )
        self.assertEqual(text, "봐 링크 그리고 랑 코드 끝")

    def test_truncates_and_collapses_whitespace(self) -> None:
        text = sanitize_tts_text("가   나\n다", max_chars=4)
        self.assertEqual(text, "가 나")

    def test_emoji_or_link_only_can_become_empty_or_placeholder(self) -> None:
        self.assertEqual(sanitize_tts_text("<:only:1>"), "")
        self.assertEqual(sanitize_tts_text("https://a.example"), "링크")


class PrefStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmpdir.name, "tts_prefs.json")
        self.store = TtsPrefStore(path=self.path)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_default_is_gtts(self) -> None:
        self.assertEqual(self.store.get(1), DEFAULT_VOICE_ID)
        self.assertEqual(voice_label(self.store.get(1)), "구글 (기본)")

    def test_set_and_persist(self) -> None:
        self.assertEqual(self.store.set(7, "injoon"), "injoon")
        again = TtsPrefStore(path=self.path)
        self.assertEqual(again.get(7), "injoon")
        self.assertEqual(voice_label(again.get(7)), "인준 (남성)")

    def test_atomic_file_shape(self) -> None:
        self.store.set(1, "sunhi")
        self.store.set(2, "hyunsu")
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw, {"1": "sunhi", "2": "hyunsu"})
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_unknown_voice_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.store.set(1, "unknown")
        self.assertEqual(self.store.get(1), DEFAULT_VOICE_ID)

    def test_corrupt_file_starts_empty(self) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not-json")
        store = TtsPrefStore(path=self.path)
        self.assertEqual(store.get(1), DEFAULT_VOICE_ID)
        store.set(1, "sunhi")
        self.assertEqual(TtsPrefStore(path=self.path).get(1), "sunhi")

    def test_four_voices_registered(self) -> None:
        self.assertEqual(set(VOICES), {"gtts", "sunhi", "injoon", "hyunsu"})
        self.assertEqual(VOICES["sunhi"].edge_voice, "ko-KR-SunHiNeural")
        self.assertEqual(VOICES["injoon"].edge_voice, "ko-KR-InJoonNeural")
        self.assertEqual(VOICES["hyunsu"].edge_voice, "ko-KR-HyunsuMultilingualNeural")


class SynthesizeFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_gtts_falls_back_to_sunhi(self) -> None:
        calls: list[str] = []

        def gtts_writer(text: str, path: str) -> None:
            calls.append("gtts")
            raise RuntimeError("gtts down")

        async def edge_writer(text: str, path: str, voice: str) -> None:
            calls.append(voice)
            with open(path, "wb") as f:
                f.write(b"ok")

        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            engine = await synthesize_to_file(
                "안녕",
                "gtts",
                path,
                gtts_writer=gtts_writer,
                edge_writer=edge_writer,
            )
            self.assertEqual(engine, "edge")
            self.assertEqual(calls, ["gtts", "ko-KR-SunHiNeural"])
        finally:
            os.remove(path)

    async def test_edge_falls_back_to_gtts(self) -> None:
        calls: list[str] = []

        def gtts_writer(text: str, path: str) -> None:
            calls.append("gtts")
            with open(path, "wb") as f:
                f.write(b"ok")

        async def edge_writer(text: str, path: str, voice: str) -> None:
            calls.append(voice)
            raise RuntimeError("edge down")

        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            engine = await synthesize_to_file(
                "안녕",
                "injoon",
                path,
                gtts_writer=gtts_writer,
                edge_writer=edge_writer,
            )
            self.assertEqual(engine, "gtts")
            self.assertEqual(calls, ["ko-KR-InJoonNeural", "gtts"])
        finally:
            os.remove(path)

    async def test_gtts_writer_runs_off_event_loop(self) -> None:
        loop_ids: list[int] = []

        def gtts_writer(text: str, path: str) -> None:
            try:
                asyncio.get_running_loop()
                loop_ids.append(1)
            except RuntimeError:
                loop_ids.append(0)
            with open(path, "wb") as f:
                f.write(b"ok")

        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            engine = await synthesize_to_file("안녕", "gtts", path, gtts_writer=gtts_writer)
            self.assertEqual(engine, "gtts")
            self.assertEqual(loop_ids, [0])
        finally:
            os.remove(path)


class ChannelBindingTests(unittest.TestCase):
    def test_readable_ids_fall_back_when_dedicated_channel_cleared(self) -> None:
        self.assertEqual(readable_channel_ids(10, 20, 0), {10, 20})

    def test_readable_ids_lock_to_dedicated_channel(self) -> None:
        self.assertEqual(readable_channel_ids(10, 20, 30), {30})

    def test_manager_reads_only_dedicated_channel_when_locked(self) -> None:
        manager = TtsManager(extra_channel_id=30, play_fn=AsyncMock())
        self.assertFalse(manager.is_readable_channel(1, 30))
        manager.bind(1, text_channel_id=10, voice_channel_id=20)
        self.assertTrue(manager.is_readable_channel(1, 30))
        self.assertFalse(manager.is_readable_channel(1, 10))
        self.assertFalse(manager.is_readable_channel(1, 20))
        self.assertFalse(manager.is_readable_channel(1, 99))
        self.assertFalse(manager.is_readable_channel(2, 30))

    def test_manager_reads_join_and_voice_chat_when_unlocked(self) -> None:
        manager = TtsManager(extra_channel_id=0, play_fn=AsyncMock())
        manager.bind(1, text_channel_id=10, voice_channel_id=20)
        self.assertTrue(manager.is_readable_channel(1, 10))
        self.assertTrue(manager.is_readable_channel(1, 20))
        self.assertFalse(manager.is_readable_channel(1, 30))

    def test_commands_locked_to_dedicated_channel(self) -> None:
        locked = 1584474905255346227
        self.assertEqual(
            tts_channel_lock_message(1, locked),
            "TTS 기능은 <#1584474905255346227> 채널에서만 사용할 수 있어요.",
        )
        self.assertIsNone(tts_channel_lock_message(locked, locked))
        self.assertIsNone(tts_channel_lock_message(1, 0))


class QueueCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.prefs = TtsPrefStore(path=os.path.join(self._tmpdir.name, "tts_prefs.json"))
        self.played: list[str] = []
        self.synth_paths: list[str] = []

        async def synth(text: str, voice_id: str, path: str) -> str:
            self.synth_paths.append(path)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return "gtts"

        async def play(guild_id: int, path: str) -> None:
            with open(path, encoding="utf-8") as f:
                self.played.append(f.read())
            await asyncio.sleep(0.01)

        self.manager = TtsManager(
            prefs=self.prefs,
            synthesize_fn=synth,
            play_fn=play,
            extra_channel_id=0,
        )

    async def asyncTearDown(self) -> None:
        for guild_id in list(self.manager._sessions):
            await self.manager.stop(guild_id)
        self._tmpdir.cleanup()

    async def test_plays_in_order_and_deletes_temp_files(self) -> None:
        self.manager.bind(1, 10, 20)
        await self.manager.enqueue(1, "하나", 1)
        await self.manager.enqueue(1, "둘", 1)
        session = self.manager.session(1)
        assert session is not None
        await session.queue.join()
        self.assertEqual(self.played, ["하나", "둘"])
        for path in self.synth_paths:
            self.assertFalse(os.path.exists(path))

    async def test_stop_clears_queue_session_and_files(self) -> None:
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_play(guild_id: int, path: str) -> None:
            started.set()
            await release.wait()

        self.manager._play = slow_play
        self.manager.bind(1, 10, 20)
        await self.manager.enqueue(1, "재생중", 1)
        await self.manager.enqueue(1, "대기중", 1)
        await started.wait()
        session = self.manager.session(1)
        assert session is not None
        leftover = list(session.temp_paths)
        await self.manager.stop(1)
        release.set()
        self.assertFalse(self.manager.is_bound(1))
        self.assertEqual(self.manager.pending_count(1), 0)
        self.assertIsNone(self.manager.session(1))
        for path in leftover:
            self.assertFalse(os.path.exists(path))
        self.assertEqual(self.played, [])

    async def test_stop_is_idempotent(self) -> None:
        await self.manager.stop(99)
        self.manager.bind(1, 10, 20)
        await self.manager.stop(1)
        await self.manager.stop(1)
        self.assertFalse(self.manager.is_bound(1))


class GuildSessionShapeTests(unittest.TestCase):
    def test_session_starts_with_empty_queue(self) -> None:
        session = GuildTtsSession(guild_id=1, text_channel_id=2, voice_channel_id=3)
        self.assertEqual(session.queue.qsize(), 0)
        self.assertFalse(session.stopping)


if __name__ == "__main__":
    unittest.main()
