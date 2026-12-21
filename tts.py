# tts.py
# 음성 채널 TTS. 목소리 목록, 사용자별 설정, 문장 다듬기, 합성, 길드별 재생 큐를 담당합니다.

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

import discord

import config
from store import DATA_FILE

log = logging.getLogger("schoolparty-bot")

TTS_PREFS_FILE = os.environ.get(
    "TTS_PREFS_FILE",
    os.path.join(os.path.dirname(os.path.abspath(DATA_FILE)), "tts_prefs.json"),
)

DEFAULT_VOICE_ID = "gtts"
FALLBACK_EDGE_VOICE = "ko-KR-SunHiNeural"
COMMAND_PREFIXES = ("!", "/", ";", ".")

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_CUSTOM_EMOJI_RE = re.compile(r"<a?:[A-Za-z0-9_]+:\d+>")
_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Voice:
    id: str
    label: str
    engine: str  # "gtts" 또는 "edge"
    edge_voice: Optional[str] = None


VOICES: dict[str, Voice] = {
    "gtts": Voice(id="gtts", label="구글 (기본)", engine="gtts"),
    "sunhi": Voice(id="sunhi", label="선희 (여성)", engine="edge", edge_voice="ko-KR-SunHiNeural"),
    "injoon": Voice(id="injoon", label="인준 (남성)", engine="edge", edge_voice="ko-KR-InJoonNeural"),
    "hyunsu": Voice(
        id="hyunsu",
        label="현수 (남성)",
        engine="edge",
        edge_voice="ko-KR-HyunsuMultilingualNeural",
    ),
}


def voice_label(voice_id: str) -> str:
    voice = VOICES.get(voice_id) or VOICES[DEFAULT_VOICE_ID]
    return voice.label


def normalize_voice_id(voice_id: str | None) -> str:
    if voice_id in VOICES:
        return voice_id
    return DEFAULT_VOICE_ID


class TtsPrefStore:
    """user_id(str) -> 목소리 id. requests.json 과 같은 디렉터리에 원자적으로 저장합니다."""

    def __init__(self, path: str | None = None) -> None:
        self._path = path or TTS_PREFS_FILE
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
                voice_id = str(value).strip() if value is not None else ""
                if uid and voice_id in VOICES:
                    cleaned[uid] = voice_id
            self._by_user = cleaned
        except (json.JSONDecodeError, TypeError, OSError):
            pass

    def _save(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self._path)), exist_ok=True)
        tmp = f"{self._path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._by_user, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._path)

    def get(self, user_id: int) -> str:
        return normalize_voice_id(self._by_user.get(str(user_id)))

    def set(self, user_id: int, voice_id: str) -> str:
        chosen = normalize_voice_id(voice_id)
        if voice_id not in VOICES:
            raise ValueError(f"알 수 없는 목소리입니다: {voice_id}")
        self._by_user[str(user_id)] = chosen
        self._save()
        return chosen


tts_prefs = TtsPrefStore()


def should_skip_tts_source(
    *,
    is_dm: bool,
    author_is_bot: bool,
    is_webhook: bool,
    content: str,
) -> bool:
    if is_dm or author_is_bot or is_webhook:
        return True
    if not (content or "").strip():
        return True
    return content.startswith(COMMAND_PREFIXES)


def sanitize_tts_text(text: str, max_chars: int | None = None) -> str:
    """읽을 문장으로 다듬습니다. 남는 글자가 없으면 빈 문자열을 반환합니다."""
    limit = config.TTS_MAX_CHARS if max_chars is None else max_chars
    cleaned = text or ""
    cleaned = _FENCED_CODE_RE.sub(" 코드 ", cleaned)
    cleaned = _URL_RE.sub("링크", cleaned)
    cleaned = _CUSTOM_EMOJI_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if limit > 0 and len(cleaned) > limit:
        cleaned = cleaned[:limit].rstrip()
    return cleaned


def _write_gtts(text: str, path: str) -> None:
    from gtts import gTTS

    gTTS(text=text, lang="ko").save(path)


async def _write_edge(text: str, path: str, voice: str) -> None:
    import edge_tts

    await edge_tts.Communicate(text, voice).save(path)


GttsWriter = Callable[[str, str], None]
EdgeWriter = Callable[[str, str, str], Awaitable[None]]


async def synthesize_to_file(
    text: str,
    voice_id: str,
    path: str,
    *,
    gtts_writer: GttsWriter | None = None,
    edge_writer: EdgeWriter | None = None,
) -> str:
    """선택한 목소리로 mp3를 만듭니다. 실패하면 다른 엔진으로 한 번 대체합니다.
    반환값은 실제로 쓴 엔진 이름입니다 ("gtts" 또는 "edge")."""
    chosen = VOICES[normalize_voice_id(voice_id)]
    write_gtts = gtts_writer or _write_gtts
    write_edge = edge_writer or _write_edge

    async def run_gtts() -> None:
        await asyncio.to_thread(write_gtts, text, path)

    async def run_edge(edge_voice: str) -> None:
        await write_edge(text, path, edge_voice)

    if chosen.engine == "gtts":
        try:
            await run_gtts()
            return "gtts"
        except Exception as primary_error:
            log.warning("gTTS 합성에 실패해 edge-tts(선희)로 대체합니다: %s", primary_error)
            try:
                await run_edge(FALLBACK_EDGE_VOICE)
                return "edge"
            except Exception:
                log.exception("edge-tts 대체 합성도 실패했습니다.")
                raise
    try:
        await run_edge(chosen.edge_voice or FALLBACK_EDGE_VOICE)
        return "edge"
    except Exception as primary_error:
        log.warning("edge-tts 합성에 실패해 gTTS로 대체합니다: %s", primary_error)
        try:
            await run_gtts()
            return "gtts"
        except Exception:
            log.exception("gTTS 대체 합성도 실패했습니다.")
            raise


def cleanup_audio_file(path: str | None) -> None:
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


async def play_ffmpeg(voice_client: discord.VoiceClient, path: str) -> None:
    loop = asyncio.get_running_loop()
    done: asyncio.Future[None] = loop.create_future()

    def _after(error: Exception | None) -> None:
        def _resolve() -> None:
            if done.done():
                return
            if error:
                done.set_exception(error)
            else:
                done.set_result(None)

        loop.call_soon_threadsafe(_resolve)

    voice_client.play(discord.FFmpegPCMAudio(path), after=_after)
    await done


def readable_channel_ids(
    text_channel_id: int,
    voice_channel_id: int,
    extra_channel_id: int = 0,
) -> set[int]:
    # TTS_CHANNEL_ID가 있으면 그 채널만 읽습니다. 없으면 /입장 채널과 음성 채널 채팅을 읽습니다.
    if extra_channel_id:
        return {extra_channel_id}
    return {text_channel_id, voice_channel_id}


def tts_channel_lock_message(command_channel_id: int | None, tts_channel_id: int) -> str | None:
    """전용 채널이 정해져 있고 다른 채널에서 명령을 쓰면 안내 문구를 반환합니다."""
    if tts_channel_id and command_channel_id != tts_channel_id:
        return f"TTS 기능은 <#{tts_channel_id}> 채널에서만 사용할 수 있어요."
    return None


@dataclass
class TtsJob:
    text: str
    user_id: int


@dataclass
class GuildTtsSession:
    guild_id: int
    text_channel_id: int
    voice_channel_id: int
    queue: asyncio.Queue[TtsJob | None] = field(default_factory=asyncio.Queue)
    worker: Optional[asyncio.Task[None]] = None
    temp_paths: set[str] = field(default_factory=set)
    stopping: bool = False


PlayFn = Callable[[int, str], Awaitable[None]]
StopPlayFn = Callable[[int], Awaitable[None]]
SynthFn = Callable[[str, str, str], Awaitable[str]]


class TtsManager:
    """길드마다 읽기 채널과 재생 큐를 하나씩 둡니다."""

    def __init__(
        self,
        *,
        prefs: TtsPrefStore | None = None,
        synthesize_fn: SynthFn | None = None,
        play_fn: PlayFn | None = None,
        stop_play_fn: StopPlayFn | None = None,
        extra_channel_id: int | None = None,
    ) -> None:
        self.prefs = prefs or tts_prefs
        self._synthesize = synthesize_fn or synthesize_to_file
        self._play = play_fn
        self._stop_play = stop_play_fn
        self._extra_channel_id = (
            config.TTS_CHANNEL_ID if extra_channel_id is None else extra_channel_id
        )
        self._sessions: dict[int, GuildTtsSession] = {}

    def bind(self, guild_id: int, text_channel_id: int, voice_channel_id: int) -> None:
        session = self._sessions.get(guild_id)
        if session is None:
            session = GuildTtsSession(
                guild_id=guild_id,
                text_channel_id=text_channel_id,
                voice_channel_id=voice_channel_id,
            )
            self._sessions[guild_id] = session
        else:
            session.text_channel_id = text_channel_id
            session.voice_channel_id = voice_channel_id
            session.stopping = False

    def update_voice_channel(self, guild_id: int, voice_channel_id: int) -> None:
        session = self._sessions.get(guild_id)
        if session is not None:
            session.voice_channel_id = voice_channel_id

    def session(self, guild_id: int) -> GuildTtsSession | None:
        return self._sessions.get(guild_id)

    def is_bound(self, guild_id: int) -> bool:
        return guild_id in self._sessions

    def is_readable_channel(self, guild_id: int, channel_id: int) -> bool:
        session = self._sessions.get(guild_id)
        if session is None:
            return False
        return channel_id in readable_channel_ids(
            session.text_channel_id,
            session.voice_channel_id,
            self._extra_channel_id,
        )

    def pending_count(self, guild_id: int) -> int:
        session = self._sessions.get(guild_id)
        if session is None:
            return 0
        return session.queue.qsize()

    async def enqueue(self, guild_id: int, text: str, user_id: int) -> bool:
        session = self._sessions.get(guild_id)
        if session is None or session.stopping or not text:
            return False
        self._ensure_worker(session)
        await session.queue.put(TtsJob(text=text, user_id=user_id))
        return True

    async def stop(self, guild_id: int) -> None:
        session = self._sessions.pop(guild_id, None)
        if session is None:
            return
        session.stopping = True
        self._drain_queue(session)
        if self._stop_play is not None:
            try:
                await self._stop_play(guild_id)
            except Exception:
                log.exception("TTS 재생 중단에 실패했습니다.")
        if session.worker is not None:
            session.worker.cancel()
            try:
                await session.worker
            except asyncio.CancelledError:
                pass
            session.worker = None
        self._drain_queue(session)
        for path in list(session.temp_paths):
            cleanup_audio_file(path)
        session.temp_paths.clear()

    def _ensure_worker(self, session: GuildTtsSession) -> None:
        if session.worker is None or session.worker.done():
            session.worker = asyncio.create_task(self._run_worker(session.guild_id))

    def _drain_queue(self, session: GuildTtsSession) -> None:
        while True:
            try:
                session.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            else:
                session.queue.task_done()

    async def _run_worker(self, guild_id: int) -> None:
        while True:
            session = self._sessions.get(guild_id)
            if session is None or session.stopping:
                return
            job = await session.queue.get()
            try:
                if job is None or session.stopping:
                    return
                await self._speak(session, job)
            finally:
                session.queue.task_done()

    async def _speak(self, session: GuildTtsSession, job: TtsJob) -> None:
        fd, path = tempfile.mkstemp(prefix="tts-", suffix=".mp3")
        os.close(fd)
        session.temp_paths.add(path)
        try:
            voice_id = self.prefs.get(job.user_id)
            await self._synthesize(job.text, voice_id, path)
            if session.stopping:
                return
            if self._play is None:
                log.error("TTS 재생 함수가 없어 문장을 건너뜁니다.")
                return
            await self._play(session.guild_id, path)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("TTS 재생에 실패했습니다.")
        finally:
            cleanup_audio_file(path)
            session.temp_paths.discard(path)
