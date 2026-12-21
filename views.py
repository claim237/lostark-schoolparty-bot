# views.py
# 버튼 / 셀렉트 메뉴 / 모달 등 모든 상호작용(UI) 컴포넌트를 모아둔 파일입니다.
#
# 흐름 (LOSTARK_API_KEY 설정 시):
#   PanelView -> (저장된 대표 캐릭터 있으면) 원정대 셀렉트 / (없으면) CharacterNameModal
#     -> CharacterSelectView -> RequestBuilderView ...
# API 키가 없으면 기존처럼 RequestBuilderView에서 바로 시작합니다.

from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta

import discord

import config
import embeds
from classes import class_option_groups, classes_of, role_of
from korean import josa
from lostark_api import (
    LostArkApiError,
    SiblingCharacter,
    fetch_siblings,
    validate_character_name,
)
from raids import (
    all_raid_names,
    available_raid_names,
    available_raid_names_for_item_level,
    category_of,
    difficulties_for_item_level,
    difficulties_of,
    filter_characters_for_raid,
    is_item_level_eligible,
    min_item_level_of,
    party_size_of,
    role_caps_of,
    tag_name_of,
)
from store import (
    STATUS_CLOSED,
    STATUS_DONE,
    STATUS_OPEN,
    PartyRequest,
    accepts_joins,
    is_active_status,
    store,
    toggle_recruit_status,
)
from user_characters import user_characters

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]

# 캐릭터 인증/선택을 따로 하지 않는 서버라, "역할"만 딜러/서포터 두 가지로 고르고
# 그 역할 안에서 세부 직업까지 고릅니다. (직업 목록은 classes.py 참고)
ROLE_OPTIONS = ["딜러", "서포터"]
ROLE_EMOJI = {"딜러": "⚔️", "서포터": "🛡️"}

# 숙련도: 참가자들이 그 레이드 공략에 얼마나 익숙한지를 나타냅니다.
SKILL_LEVELS = ["숙련", "반숙", "클경", "트라이"]


def is_verified(member: discord.abc.User) -> bool:
    if not isinstance(member, discord.Member):
        return False
    return any(role.name == config.VERIFIED_ROLE_NAME for role in member.roles)


def new_request_id() -> str:
    return str(int(time.time() * 1000))


def format_date_label(iso_date: str) -> str:
    d = datetime.fromisoformat(iso_date).date()
    return f"{d.month}월 {d.day}일 ({WEEKDAYS[d.weekday()]})"


HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
DATE_LABEL_RE = re.compile(
    r"^(?:(\d{4})-(\d{1,2})-(\d{1,2})|(\d{1,2})월\s*(\d{1,2})일(?:\s*\([^)]+\))?|(\d{1,2})[./](\d{1,2}))$"
)


def split_candidate_slot(slot: str) -> tuple[str, str]:
    if ": " in slot:
        date_part, time_part = slot.split(": ", 1)
        return date_part.strip(), time_part.strip()
    return slot.strip(), ""


def parse_hhmm(text: str) -> tuple[int, int] | None:
    match = HHMM_RE.match(text.strip())
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def format_hhmm(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def _normalize_edit_block(text: str) -> str:
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def edit_prefill_fields(req: PartyRequest) -> tuple[str, str, str]:
    dates: list[str] = []
    times: list[str] = []
    for slot in req.candidate_slots:
        date_part, time_part = split_candidate_slot(slot)
        dates.append(date_part)
        times.append(time_part)
    dates_text = "\n".join(dates)
    if times and all(item == times[0] for item in times):
        times_text = times[0]
    else:
        times_text = "\n".join(times)
    return dates_text, times_text, req.note


def _split_edit_dates(text: str) -> list[str]:
    parts: list[str] = []
    for line in text.replace(",", "\n").splitlines():
        token = line.strip()
        if token:
            parts.append(token)
    return parts


def _split_edit_times(text: str) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines:
        return lines
    stripped = text.strip()
    return [stripped] if stripped else []


def _upcoming_dates(now: datetime) -> list[date]:
    start = now.astimezone(config.KST).date()
    return [start + timedelta(days=i) for i in range(config.DATE_RANGE_DAYS)]


def _resolve_edit_date(token: str, now: datetime) -> date | None:
    raw = token.strip()
    upcoming = _upcoming_dates(now)
    by_label = {format_date_label(d.isoformat()): d for d in upcoming}
    if raw in by_label:
        return by_label[raw]
    match = DATE_LABEL_RE.match(raw)
    if match is None:
        return None
    if match.group(1):
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        try:
            parsed = date(year, month, day)
        except ValueError:
            return None
        return parsed if parsed in upcoming else None
    if match.group(4):
        month, day = int(match.group(4)), int(match.group(5))
    else:
        month, day = int(match.group(6)), int(match.group(7))
    for candidate in upcoming:
        if candidate.month == month and candidate.day == day:
            return candidate
    return None


def _expand_times(times: list[str], count: int) -> list[str] | str:
    if not times:
        return "시간을 입력해주세요."
    if len(times) == 1:
        return times * count
    if len(times) == count:
        return times
    return "시간 줄 수는 날짜 수와 같거나, 모든 날짜에 쓸 시간 하나여야 해요."


def _normalize_time_text(time_text: str, *, require_hhmm: bool) -> str | None:
    parsed = parse_hhmm(time_text)
    if parsed is not None:
        return format_hhmm(*parsed)
    if require_hhmm:
        return None
    stripped = time_text.strip()
    return stripped or None


def apply_request_edit(
    req: PartyRequest,
    dates_text: str,
    time_text: str,
    note: str,
    now: datetime | None = None,
) -> tuple[list[str], str] | str:
    """수정 모달 입력을 candidate_slots와 note로 바꿉니다. 실패하면 한국어 오류 문자열을 반환합니다."""
    now = now or datetime.now(config.KST)
    prefill_dates, prefill_times, _ = edit_prefill_fields(req)
    dates_unchanged = _normalize_edit_block(dates_text) == _normalize_edit_block(prefill_dates)
    times_unchanged = _normalize_edit_block(time_text) == _normalize_edit_block(prefill_times)
    cleaned_note = note.strip()

    if dates_unchanged and times_unchanged:
        return list(req.candidate_slots), cleaned_note

    if dates_unchanged:
        date_labels = [split_candidate_slot(slot)[0] for slot in req.candidate_slots]
        resolved_dates: list[date | None] = [
            _resolve_edit_date(label, now) for label in date_labels
        ]
    else:
        tokens = _split_edit_dates(dates_text)
        if not tokens:
            return "날짜를 하나 이상 입력해주세요."
        if len(tokens) > config.MAX_DATE_SELECTIONS:
            return f"날짜는 최대 {config.MAX_DATE_SELECTIONS}개까지 넣을 수 있어요."
        resolved_dates = []
        date_labels = []
        seen: set[str] = set()
        for token in tokens:
            parsed = _resolve_edit_date(token, now)
            if parsed is None:
                return (
                    "날짜는 오늘부터 "
                    f"{config.DATE_RANGE_DAYS}일 안의 날짜로 적어주세요. "
                    "예: 12월 21일 (월) 또는 2026-12-21"
                )
            iso = parsed.isoformat()
            if iso in seen:
                return "같은 날짜를 두 번 넣을 수 없어요."
            seen.add(iso)
            resolved_dates.append(parsed)
            date_labels.append(format_date_label(iso))

    expanded = _expand_times(_split_edit_times(time_text), len(date_labels))
    if isinstance(expanded, str):
        return expanded

    require_hhmm = not times_unchanged
    slots: list[str] = []
    for label, raw_time, resolved in zip(date_labels, expanded, resolved_dates):
        normalized = _normalize_time_text(raw_time, require_hhmm=require_hhmm)
        if normalized is None:
            return "시간은 HH:MM 형식으로 입력해주세요. 예: 21:00"
        hhmm = parse_hhmm(normalized)
        if hhmm is not None and resolved is not None:
            slot_dt = datetime(
                resolved.year, resolved.month, resolved.day, hhmm[0], hhmm[1], tzinfo=config.KST
            )
            if slot_dt <= now.astimezone(config.KST):
                return "이미 지난 날짜/시간은 넣을 수 없어요. 지금(KST) 이후로 적어주세요."
        slots.append(f"{label}: {normalized}")
    if not slots:
        return "희망 일정을 하나 이상 남겨주세요."
    return slots, cleaned_note


def request_thread_title(request: PartyRequest) -> str:
    title = f"[{request.difficulty}]"
    if request.skill_level:
        title += f" {request.skill_level}"
    title += f" {request.raid}"
    if request.candidate_slots:
        title += f" · {request.candidate_slots[0]}"
    return title[:100]


def request_view_for(req: PartyRequest) -> RequestView:
    return RequestView(req.id, category=req.category, status=req.status)


def join_block_message(req: PartyRequest | None) -> str | None:
    if req is None:
        return "요청 정보를 찾을 수 없어요."
    if req.status == STATUS_DONE:
        return f"이미 완료된 {req.category}{josa(req.category, '이라', '라')} 참가할 수 없어요."
    if not accepts_joins(req.status):
        return "모집이 마감되어 참가할 수 없어요."
    return None


def upcoming_date_options() -> list[tuple[str, str]]:
    """(value, label) 목록: 오늘부터 config.DATE_RANGE_DAYS일 뒤까지."""
    now = datetime.now(config.KST)
    out: list[tuple[str, str]] = []
    for i in range(config.DATE_RANGE_DAYS):
        d = (now + timedelta(days=i)).date()
        label = format_date_label(d.isoformat())
        if i == 0:
            label += " (오늘)"
        out.append((d.isoformat(), label))
    return out


# ---------------------------------------------------------------------------
# 1) 고정 패널의 "레이드 요청하기" 버튼
# ---------------------------------------------------------------------------

class PanelView(discord.ui.View):
    """서버 채널에 한 번 올려두는 고정 패널. custom_id가 고정되어 있어 봇 재시작 후에도 동작합니다.
    category를 "레이드"/"학원팟" 등으로 바꾸면 문구만 바뀐 같은 패널을 여러 개 만들 수 있습니다
    (custom_id에 category를 포함시켜 서로 다른 패널로 구분됩니다)."""

    def __init__(self, category: str = "레이드") -> None:
        super().__init__(timeout=None)
        self.category = category
        self.open_request.custom_id = f"schoolparty:open_request:{category}"
        self.open_request.label = f"{category} 요청하기"

    @discord.ui.button(emoji="📋", style=discord.ButtonStyle.primary)
    async def open_request(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if config.REQUIRE_VERIFIED_ROLE and not is_verified(interaction.user):
            await interaction.response.send_message(
                f"❌ 캐릭터 인증(**{config.VERIFIED_ROLE_NAME}**)이 완료된 유저만 요청할 수 있어요.",
                ephemeral=True,
            )
            return

        if config.lostark_api_configured():
            await begin_character_link(
                interaction, mode="request", category=self.category
            )
            return

        view = RequestBuilderView(author_id=interaction.user.id, category=self.category)
        await interaction.response.send_message(
            embed=embeds.builder_embed(None, None, [], category=self.category), view=view, ephemeral=True
        )
        view.message = await interaction.original_response()


# ---------------------------------------------------------------------------
# 1-1) 캐릭터명 모달 + 원정대 캐릭터 선택 (API 연동)
# ---------------------------------------------------------------------------

async def begin_character_link(
    interaction: discord.Interaction,
    *,
    mode: str,
    category: str = "레이드",
    request_id: str | None = None,
    join_role: str | None = None,
    force_modal: bool = False,
) -> None:
    """대표 캐릭터가 저장돼 있으면 API로 바로 셀렉트를 열고, 없거나 실패하면 모달로 폴백합니다."""
    saved = None if force_modal else user_characters.get(interaction.user.id)

    if not saved:
        if interaction.response.is_done():
            await interaction.followup.send(
                "대표 캐릭터를 등록하려면 아래 버튼을 눌러주세요.",
                view=OpenCharacterNameModalView(
                    author_id=interaction.user.id,
                    mode=mode,
                    category=category,
                    request_id=request_id,
                    join_role=join_role,
                ),
                ephemeral=True,
            )
        else:
            await interaction.response.send_modal(
                CharacterNameModal(
                    mode=mode,
                    category=category,
                    request_id=request_id,
                    join_role=join_role,
                )
            )
        return

    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)

    try:
        siblings = await fetch_siblings(saved)
    except LostArkApiError as e:
        await interaction.followup.send(
            f"❌ 저장된 대표 캐릭터로 조회하지 못했어요. 캐릭터명이 바뀌었거나 삭제됐을 수 있어요.\n"
            f"{e.user_message}\n아래 버튼으로 다시 등록해주세요.",
            view=OpenCharacterNameModalView(
                author_id=interaction.user.id,
                mode=mode,
                category=category,
                request_id=request_id,
                join_role=join_role,
            ),
            ephemeral=True,
        )
        return

    await _send_character_select(
        interaction,
        author_id=interaction.user.id,
        mode=mode,
        category=category,
        siblings=siblings,
        lookup_name=saved,
        request_id=request_id,
        join_role=join_role,
        content=f"저장된 대표 캐릭터(**{saved}**) 원정대입니다. 아이템 레벨은 방금 API에서 가져온 값이에요.",
    )


async def _send_character_select(
    interaction: discord.Interaction,
    *,
    author_id: int,
    mode: str,
    category: str,
    siblings: list[SiblingCharacter],
    lookup_name: str,
    request_id: str | None,
    join_role: str | None,
    content: str,
) -> None:
    filtered: list[SiblingCharacter] = list(siblings)
    fallback = OpenCharacterNameModalView(
        author_id=author_id,
        mode=mode,
        category=category,
        request_id=request_id,
        join_role=join_role,
    )

    # 참가: store에 저장된 모집의 raid/difficulty를 기준으로 필터 (생성 흐름과 동일 판정)
    join_raid: str | None = None
    join_difficulty: str | None = None
    if mode == "join" and request_id:
        req = store.get(request_id)
        blocked = join_block_message(req)
        if blocked:
            await interaction.followup.send(blocked, ephemeral=True)
            return
        assert req is not None
        join_raid = req.raid
        join_difficulty = req.difficulty

    if mode == "join" and join_role:
        filtered = [c for c in filtered if role_of(c.character_class) == join_role]
        if not filtered:
            await interaction.followup.send(
                f"❌ 원정대에서 **{join_role}** 직업을 찾지 못했어요. "
                "다른 캐릭터명으로 다시 등록하거나, 역할 버튼을 바꿔보세요.",
                view=fallback,
                ephemeral=True,
            )
            return

    if mode == "join" and join_raid is not None and join_difficulty is not None:
        required = min_item_level_of(join_raid, join_difficulty)
        filtered = filter_characters_for_raid(filtered, join_raid, join_difficulty)
        if not filtered:
            if required is None:
                msg = (
                    f"❌ **{join_raid} {join_difficulty}**에 입장 가능한 캐릭터가 원정대에 없어요."
                )
            else:
                msg = (
                    f"❌ **{join_raid} {join_difficulty}** 입장에는 아이템 레벨 "
                    f"**{required:.0f}** 이상이 필요해요. 조건에 맞는 캐릭터가 원정대에 없어요."
                )
            await interaction.followup.send(msg, view=fallback, ephemeral=True)
            return

    view = CharacterSelectView(
        author_id=author_id,
        mode=mode,
        category=category,
        siblings=filtered,
        lookup_name=lookup_name,
        request_id=request_id,
        join_role=join_role,
    )
    if interaction.response.is_done():
        await interaction.followup.send(content=content, view=view, ephemeral=True)
    else:
        await interaction.response.send_message(content=content, view=view, ephemeral=True)


class OpenCharacterNameModalView(discord.ui.View):
    """defer 이후에는 모달을 바로 못 띄우므로, 버튼으로 모달을 엽니다."""

    def __init__(
        self,
        *,
        author_id: int,
        mode: str,
        category: str,
        request_id: str | None = None,
        join_role: str | None = None,
    ) -> None:
        super().__init__(timeout=300)
        self.author_id = author_id
        self.mode = mode
        self.category = category
        self.request_id = request_id
        self.join_role = join_role

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("본인만 조작할 수 있어요.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="캐릭터명 입력", emoji="🧙", style=discord.ButtonStyle.primary)
    async def open_modal(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            CharacterNameModal(
                mode=self.mode,
                category=self.category,
                request_id=self.request_id,
                join_role=self.join_role,
            )
        )


class CharacterNameModal(discord.ui.Modal):
    def __init__(
        self,
        *,
        mode: str,
        category: str = "레이드",
        request_id: str | None = None,
        join_role: str | None = None,
    ) -> None:
        super().__init__(title="캐릭터명 입력")
        self.mode = mode  # "request" | "join"
        self.category = category
        self.request_id = request_id
        self.join_role = join_role
        self.character_input = discord.ui.TextInput(
            label="로스트아크 캐릭터명",
            placeholder="원정대에 있는 캐릭터명 중 하나",
            min_length=2,
            max_length=12,
        )
        self.add_item(self.character_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            lookup_name = validate_character_name(self.character_input.value)
            siblings = await fetch_siblings(lookup_name)
        except LostArkApiError as e:
            await interaction.followup.send(f"❌ {e.user_message}", ephemeral=True)
            return

        # 조회 기준명만 저장. 아이템 레벨은 저장하지 않음.
        user_characters.set(interaction.user.id, lookup_name)

        await _send_character_select(
            interaction,
            author_id=interaction.user.id,
            mode=self.mode,
            category=self.category,
            siblings=siblings,
            lookup_name=lookup_name,
            request_id=self.request_id,
            join_role=self.join_role,
            content=(
                f"대표 캐릭터 **{lookup_name}** 으로 등록했어요. "
                "원정대 캐릭터를 선택해주세요. (아이템 레벨은 API 최신값)"
            ),
        )


class CharacterSelectView(discord.ui.View):
    def __init__(
        self,
        *,
        author_id: int,
        mode: str,
        category: str,
        siblings: list[SiblingCharacter],
        lookup_name: str,
        request_id: str | None = None,
        join_role: str | None = None,
    ) -> None:
        super().__init__(timeout=300)
        self.author_id = author_id
        self.mode = mode
        self.category = category
        # 아이템 레벨 높은 순, 디스코드 Select 옵션 상한 25개 (레벨은 항상 API 응답값)
        self.siblings = sorted(siblings, key=lambda c: c.item_level, reverse=True)[:25]
        self.lookup_name = lookup_name
        self.request_id = request_id
        self.join_role = join_role
        self.add_item(CharacterSelect(self.siblings))
        self.add_item(ReregisterCharacterButton())
        self.add_item(ClearSavedCharacterButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("본인만 조작할 수 있어요.", ephemeral=True)
            return False
        return True


class ReregisterCharacterButton(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(
            label="다른 캐릭터명으로 다시 등록",
            emoji="🔄",
            style=discord.ButtonStyle.secondary,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: CharacterSelectView = self.view  # type: ignore[assignment]
        await interaction.response.send_modal(
            CharacterNameModal(
                mode=view.mode,
                category=view.category,
                request_id=view.request_id,
                join_role=view.join_role,
            )
        )


class ClearSavedCharacterButton(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(
            label="대표 캐릭터 등록 해제",
            emoji="🗑️",
            style=discord.ButtonStyle.danger,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: CharacterSelectView = self.view  # type: ignore[assignment]
        removed = user_characters.delete(interaction.user.id)
        for item in view.children:
            item.disabled = True
        if removed:
            msg = "대표 캐릭터 등록을 해제했어요. 다음에 모집/참가할 때 다시 입력하게 됩니다."
        else:
            msg = "저장된 대표 캐릭터가 없어요."
        await interaction.response.edit_message(content=msg, view=view)


class CharacterSelect(discord.ui.Select):
    def __init__(self, siblings: list[SiblingCharacter]) -> None:
        options = [
            discord.SelectOption(
                label=c.character_name[:100],
                value=str(i),
                description=f"{c.server_name} · {c.character_class} · {c.item_level:.0f}"[:100],
            )
            for i, c in enumerate(siblings)
        ]
        super().__init__(
            placeholder="🧙 원정대 캐릭터 선택",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: CharacterSelectView = self.view  # type: ignore[assignment]
        chosen = view.siblings[int(self.values[0])]

        if view.mode == "request":
            await interaction.response.defer()
            builder = RequestBuilderView(
                author_id=view.author_id,
                category=view.category,
                character=chosen,
            )
            await interaction.edit_original_response(
                content=None,
                embed=embeds.builder_embed(
                    None,
                    None,
                    [],
                    category=view.category,
                    character=chosen.character_name,
                    item_level=chosen.item_level,
                    klass=chosen.character_class,
                ),
                view=builder,
            )
            builder.message = await interaction.original_response()
            return

        # join
        await finish_join_with_character(
            interaction,
            request_id=view.request_id or "",
            role=view.join_role or "",
            character=chosen,
            select_view=view,
        )


# ---------------------------------------------------------------------------
# 2) 요청 작성 화면: 레이드 / 난이도 / 날짜 선택
# ---------------------------------------------------------------------------

class RequestBuilderView(discord.ui.View):
    def __init__(
        self,
        author_id: int,
        category: str = "레이드",
        character: SiblingCharacter | None = None,
    ) -> None:
        super().__init__(timeout=600)
        self.author_id = author_id
        self.category = category
        self.character = character
        self.raid: str | None = None
        self.difficulty: str | None = None
        # 학원팟 패널은 숙련도를 따로 고를 필요 없이 항상 "학원팟"으로 고정합니다.
        # (레이드 패널만 숙련/반숙/트라이 중에서 고르는 select가 보여요.)
        self.skill_level: str | None = "학원팟" if category == "학원팟" else None
        self.dates: list[str] = []
        self.message: discord.Message | None = None

        item_level = character.item_level if character else None
        self.raid_select = RaidSelect(category=category, item_level=item_level)
        self.difficulty_select = DifficultySelect(category=category)
        self.date_select = DateSelect()
        self.next_button = NextButton()

        self.add_item(self.raid_select)
        self.add_item(self.difficulty_select)
        if category != "학원팟":
            self.skill_level_select = SkillLevelSelect()
            self.add_item(self.skill_level_select)
        self.add_item(self.date_select)
        self.add_item(self.next_button)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("본인이 요청 중인 항목만 조작할 수 있어요.", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(content="⏰ 시간이 초과되어 요청 작성이 취소됐어요. 다시 시도해주세요.", view=self)
            except discord.HTTPException:
                pass

    def _sync_component_state(self) -> None:
        """레이드 선택 여부에 따라 난이도 select의 옵션/활성화 상태를 갱신합니다."""
        if self.raid:
            if self.character is not None:
                diffs = difficulties_for_item_level(self.raid, self.character.item_level)
            else:
                diffs = difficulties_of(self.raid)
            if not diffs:
                self.difficulty_select.options = [
                    discord.SelectOption(label="입장 가능한 난이도 없음", value="_none")
                ]
                self.difficulty_select.disabled = True
                self.difficulty = None
            else:
                if self.difficulty not in diffs:
                    self.difficulty = None
                self.difficulty_select.options = [
                    discord.SelectOption(label=d, value=d, default=(d == self.difficulty)) for d in diffs
                ]
                self.difficulty_select.disabled = False
        else:
            self.difficulty_select.options = [
                discord.SelectOption(
                    label=f"{self.category}{josa(self.category, '을', '를')} 먼저 선택하세요", value="_none"
                )
            ]
            self.difficulty_select.disabled = True

        self.next_button.disabled = not (self.raid and self.difficulty and self.skill_level and self.dates)

    async def refresh(self, interaction: discord.Interaction) -> None:
        self._sync_component_state()
        char = self.character
        embed = embeds.builder_embed(
            self.raid,
            self.difficulty,
            [format_date_label(d) for d in self.dates],
            category=self.category,
            skill_level=self.skill_level,
            character=char.character_name if char else None,
            item_level=char.item_level if char else None,
            klass=char.character_class if char else None,
        )
        await interaction.response.edit_message(embed=embed, view=self)


class RaidSelect(discord.ui.Select):
    def __init__(self, category: str = "레이드", item_level: float | None = None) -> None:
        if item_level is not None:
            names = available_raid_names_for_item_level(item_level)
        else:
            names = available_raid_names()
        if not names:
            options = [
                discord.SelectOption(
                    label="입장 가능한 레이드 없음",
                    value="_none",
                    description="아이템 레벨이 부족해요",
                )
            ]
        else:
            options = [
                discord.SelectOption(label=name, description=category_of(name), value=name)
                # 기간이 끝난 이벤트 레이드는 빼고 보여줍니다. (raids.RAID_AVAILABLE_UNTIL)
                for name in names
            ]
        super().__init__(
            placeholder=f"⚔️ {category} 선택",
            min_values=1,
            max_values=1,
            options=options,
            disabled=not names,
        )
        # custom_id를 일부러 지정하지 않습니다. 이 화면은 유저별 ephemeral 메시지라
        # 고정 custom_id를 쓰면 동시에 여러 명이 작성할 때 서로의 View가 덮어써집니다.
        # (discord.py가 인스턴스마다 임의의 custom_id를 자동 생성해줍니다.)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RequestBuilderView = self.view  # type: ignore[assignment]
        if self.values[0] == "_none":
            await interaction.response.defer()
            return
        view.raid = self.values[0]
        view.difficulty = None  # 레이드가 바뀌면 난이도는 다시 선택하게 초기화
        for opt in self.options:
            opt.default = opt.value == self.values[0]
        await view.refresh(interaction)


class DifficultySelect(discord.ui.Select):
    def __init__(self, category: str = "레이드") -> None:
        placeholder_label = f"{category}{josa(category, '을', '를')} 먼저 선택하세요"
        super().__init__(
            placeholder=f"🎯 난이도 선택 ({placeholder_label})",
            min_values=1,
            max_values=1,
            options=[discord.SelectOption(label=placeholder_label, value="_none")],
            disabled=True,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RequestBuilderView = self.view  # type: ignore[assignment]
        if self.values[0] == "_none":
            await interaction.response.defer()
            return
        view.difficulty = self.values[0]
        for opt in self.options:
            opt.default = opt.value == self.values[0]
        await view.refresh(interaction)


class SkillLevelSelect(discord.ui.Select):
    def __init__(self) -> None:
        options = [discord.SelectOption(label=level, value=level) for level in SKILL_LEVELS]
        super().__init__(
            placeholder="🧠 숙련도 선택 (숙련 / 반숙 / 클경 / 트라이)",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RequestBuilderView = self.view  # type: ignore[assignment]
        view.skill_level = self.values[0]
        for opt in self.options:
            opt.default = opt.value == self.values[0]
        await view.refresh(interaction)


class DateSelect(discord.ui.Select):
    def __init__(self) -> None:
        options = [
            discord.SelectOption(label=label, value=value) for value, label in upcoming_date_options()
        ]
        super().__init__(
            placeholder=f"📅 날짜 선택 (복수 선택 가능, 최대 {config.MAX_DATE_SELECTIONS}개)",
            min_values=1,
            max_values=min(config.MAX_DATE_SELECTIONS, len(options)),
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RequestBuilderView = self.view  # type: ignore[assignment]
        view.dates = sorted(self.values)
        for opt in self.options:
            opt.default = opt.value in self.values
        await view.refresh(interaction)


class NextButton(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(
            label="다음 (시간 입력)",
            emoji="▶",
            style=discord.ButtonStyle.success,
            disabled=True,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RequestBuilderView = self.view  # type: ignore[assignment]
        if not (view.raid and view.difficulty and view.skill_level and view.dates):
            await interaction.response.send_message(
                f"{view.category}/난이도/숙련도/날짜를 모두 선택해주세요.", ephemeral=True
            )
            return
        await interaction.response.send_modal(DateTimeModal(view))


# ---------------------------------------------------------------------------
# 3) 날짜별 희망 시간 입력 모달
#    날짜마다 입력칸을 하나씩 동적으로 만듭니다. "21시 이후" / "20:00~22:00" /
#    "상관없음" 처럼 자유 형식으로 적을 수 있고, 정해진 시간 포맷을 강제하지
#    않습니다. (선택 가능한 날짜 자체가 이미 오늘 이후로만 제한되어 있어서
#    "현재 시간 이후"라는 요구사항은 날짜 선택 단계에서 충족됩니다.)
#    디스코드 모달은 입력칸을 최대 5개까지만 담을 수 있어서, 날짜도 최대
#    5개까지만 고를 수 있게 되어 있는 것과 정확히 맞아떨어집니다.
# ---------------------------------------------------------------------------

class DateTimeModal(discord.ui.Modal):
    def __init__(self, builder_view: RequestBuilderView) -> None:
        super().__init__(title="날짜별 희망 시간 입력")
        self.builder_view = builder_view
        self.date_inputs: list[tuple[str, discord.ui.TextInput]] = []

        for iso_date in builder_view.dates:
            text_input = discord.ui.TextInput(
                label=f"{format_date_label(iso_date)} 희망 시간",
                placeholder="예: 21시 이후 / 20:00~22:00 / 상관없음",
                max_length=60,
            )
            self.date_inputs.append((iso_date, text_input))
            self.add_item(text_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # 여기서부터는 채널 전송 등 시간이 걸리는 작업이라, 3초 응답 제한을 피하려고 먼저 defer 합니다.
        await interaction.response.defer(ephemeral=True)

        candidate_slots = [
            f"{format_date_label(iso_date)}: {text_input.value.strip()}"
            for iso_date, text_input in self.date_inputs
        ]

        # 레이드/난이도/날짜/시간까지는 다 끝났으니 작성 화면(ephemeral)은 비활성화합니다.
        self.builder_view.stop()
        if self.builder_view.message is not None:
            for item in self.builder_view.children:
                item.disabled = True
            try:
                await self.builder_view.message.edit(view=self.builder_view)
            except discord.HTTPException:
                pass

        char = self.builder_view.character
        derived_role = role_of(char.character_class) if char else None

        # API로 캐릭터·직업이 확정되면 역할 선택 단계를 건너뛰고 바로 등록합니다.
        if char is not None and derived_role is not None:
            await publish_request(
                interaction,
                requester_id=interaction.user.id,
                raid=self.builder_view.raid,  # type: ignore[arg-type]
                difficulty=self.builder_view.difficulty,  # type: ignore[arg-type]
                candidate_slots=candidate_slots,
                guild_id=interaction.guild_id,
                origin_channel=interaction.channel,
                category=self.builder_view.category,
                skill_level=self.builder_view.skill_level or "",
                role=derived_role,
                klass=char.character_class,
                character_name=char.character_name,
                item_level=char.item_level,
            )
            return

        role_view = RoleSelectView(
            requester_id=interaction.user.id,
            raid=self.builder_view.raid,  # type: ignore[arg-type]
            difficulty=self.builder_view.difficulty,  # type: ignore[arg-type]
            candidate_slots=candidate_slots,
            guild_id=interaction.guild_id,
            origin_channel=interaction.channel,
            category=self.builder_view.category,
            skill_level=self.builder_view.skill_level,  # type: ignore[arg-type]
            character=char,
        )
        await interaction.followup.send(
            embed=embeds.role_select_embed(
                self.builder_view.raid,  # type: ignore[arg-type]
                self.builder_view.difficulty,  # type: ignore[arg-type]
                candidate_slots,
                category=self.builder_view.category,
                skill_level=self.builder_view.skill_level,
                character=char.character_name if char else None,
                item_level=char.item_level if char else None,
                klass=char.character_class if char else None,
            ),
            view=role_view,
            ephemeral=True,
        )


# ---------------------------------------------------------------------------
# 요청 게시 공통 헬퍼: REQUEST_CHANNEL_ID가 일반 텍스트 채널이면 그냥 메시지로,
# 포럼 채널이면 레이드 이름으로 된 태그(+ "레이드"가 아닌 카테고리면 카테고리 태그도
# 함께)를 붙인 새 게시글(스레드)로 올립니다.
# ---------------------------------------------------------------------------

# 레이드 이름 태그와 별개로 항상 만들어두는 카테고리 태그. "레이드"는 기본값이라
# 따로 태그를 안 붙이고, "학원팟"처럼 구분하고 싶은 카테고리만 여기 추가하면 됩니다.
CATEGORY_TAG_NAMES: list[str] = ["학원팟"]


async def ensure_raid_tags(forum: discord.ForumChannel) -> discord.ForumChannel:
    """포럼 채널에 레이드별 태그(raids.tag_name_of 기준 짧은 이름)와 카테고리 태그가
    없으면 자동으로 만들어줍니다. (봇에 '채널 관리' 권한이 필요합니다. 권한이 없으면
    조용히 건너뛰고, 그 경우 태그 없이 글만 올라갑니다.) 태그가 반영된 최신 채널 객체를
    반환합니다."""
    existing_names = {t.name for t in forum.available_tags}
    needed_names = {tag_name_of(name) for name in all_raid_names()} | set(CATEGORY_TAG_NAMES)
    missing = [name for name in needed_names if name not in existing_names]
    if not missing:
        return forum
    new_tags = list(forum.available_tags) + [discord.ForumTag(name=name) for name in missing]
    try:
        updated = await forum.edit(available_tags=new_tags)
        return updated or forum
    except (discord.Forbidden, discord.HTTPException):
        return forum


async def post_request_message(
    target_channel: discord.TextChannel | discord.Thread | discord.ForumChannel,
    request: PartyRequest,
    request_view: discord.ui.View,
) -> tuple[discord.Message, int]:
    """요청 embed를 채널(또는 포럼이면 레이드 이름 태그를 붙인 새 게시글)에 올리고,
    (전송된 메시지, 그 메시지가 실제로 속한 채널/스레드 id)를 반환합니다."""
    embed = embeds.request_embed(request)
    if isinstance(target_channel, discord.ForumChannel):
        forum = await ensure_raid_tags(target_channel)
        raid_tag = discord.utils.get(forum.available_tags, name=tag_name_of(request.raid))
        applied_tags = [raid_tag] if raid_tag else []
        if request.category in CATEGORY_TAG_NAMES:
            category_tag = discord.utils.get(forum.available_tags, name=request.category)
            if category_tag:
                applied_tags.append(category_tag)
        result = await forum.create_thread(
            name=request_thread_title(request),
            embed=embed,
            view=request_view,
            applied_tags=applied_tags,
        )
        return result.message, result.thread.id
    else:
        sent = await target_channel.send(embed=embed, view=request_view)
        return sent, target_channel.id


async def refresh_request_message(client: discord.Client, req: PartyRequest) -> None:
    """참여자 변경 등이 있을 때 원본 요청 게시물(메시지/포럼 게시글)을 최신 상태로 갱신합니다."""
    if not (req.channel_id and req.message_id):
        return
    try:
        channel = client.get_channel(req.channel_id) or await client.fetch_channel(req.channel_id)
        msg = await channel.fetch_message(req.message_id)  # type: ignore[union-attr]
        # 모집중·모집마감이면 버튼이 계속 필요하고, 완료됐으면 더 이상 조작할 게 없어서 버튼을 없앱니다.
        refreshed_view = request_view_for(req) if is_active_status(req.status) else None
        await msg.edit(embed=embeds.request_embed(req), view=refreshed_view)
        if isinstance(channel, discord.Thread):
            parent = channel.parent
            new_title = request_thread_title(req)
            if isinstance(parent, discord.ForumChannel) and channel.name != new_title:
                await channel.edit(name=new_title)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass


# ---------------------------------------------------------------------------
# 3-1) 마지막 단계: 딜러 / 서포터 역할 + 세부 직업 선택
#    캐릭터 인증/선택을 하지 않는 서버라 캐릭터 대신 "역할 + 직업"만 고릅니다.
#    역할을 먼저 골라야 그 역할에 맞는 직업 목록이 뜨고, 역할/직업을 모두 고른 뒤
#    완료 버튼을 눌러야 실제로 요청이 등록됩니다. (RequestBuilderView와 같은 패턴)
# ---------------------------------------------------------------------------

class RoleSelectView(discord.ui.View):
    def __init__(
        self,
        requester_id: int,
        raid: str,
        difficulty: str,
        candidate_slots: list[str],
        guild_id: int | None,
        origin_channel: discord.abc.MessageableChannel | None,
        category: str = "레이드",
        skill_level: str | None = None,
        character: SiblingCharacter | None = None,
    ) -> None:
        super().__init__(timeout=300)
        self.requester_id = requester_id
        self.raid = raid
        self.difficulty = difficulty
        self.candidate_slots = candidate_slots
        self.guild_id = guild_id
        self.origin_channel = origin_channel
        self.category = category
        self.skill_level = skill_level
        self.character = character
        self.role: str | None = None
        self.klass: str | None = character.character_class if character else None

        self.role_select = RoleSelect()
        # 직업 select는 역할에 따라 개수가 달라질 수 있어서(디스코드 셀렉트는 옵션
        # 25개까지만 가능 — 딜러 직업이 25개를 넘으면 셀렉트를 2개로 나눕니다)
        # 리스트로 관리하고, 역할이 바뀔 때마다 _rebuild_class_selects()에서 다시 만듭니다.
        self.class_selects: list[ClassSelect] = [ClassSelect()]
        self.confirm_button = RoleConfirmButton()
        self.add_item(self.role_select)
        self.add_item(self.class_selects[0])
        self.add_item(self.confirm_button)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message("본인이 작성 중인 요청만 조작할 수 있어요.", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True

    def _rebuild_class_selects(self, group_count: int) -> None:
        """직업 select 개수가 이전과 달라졌으면(예: 딜러↔서포터로 역할이 바뀌면서
        1개↔2개로 바뀌는 경우) View에서 기존 것들을 빼고 필요한 개수만큼 새로
        만들어 끼워 넣습니다. role_select 바로 다음, confirm_button 바로 앞 자리를
        유지합니다."""
        if len(self.class_selects) == group_count:
            return
        for cs in self.class_selects:
            self.remove_item(cs)
        self.remove_item(self.confirm_button)
        self.class_selects = [ClassSelect() for _ in range(group_count)]
        for cs in self.class_selects:
            self.add_item(cs)
        self.add_item(self.confirm_button)

    def _sync_component_state(self) -> None:
        if self.role:
            groups = class_option_groups(self.role)
            self._rebuild_class_selects(len(groups))
            n = len(groups)
            for i, (cs, group) in enumerate(zip(self.class_selects, groups)):
                cs.options = [
                    discord.SelectOption(label=c, value=c, default=(c == self.klass)) for c in group
                ]
                cs.disabled = False
                cs.placeholder = (
                    f"🧑‍🎓 {self.role} 직업 선택 ({i + 1}/{n})" if n > 1 else f"🧑‍🎓 {self.role} 직업 선택"
                )
        else:
            self._rebuild_class_selects(1)
            cs = self.class_selects[0]
            cs.options = [discord.SelectOption(label="역할을 먼저 선택하세요", value="_none")]
            cs.disabled = True
            cs.placeholder = "🧑‍🎓 직업 선택 (역할을 먼저 선택하세요)"

        self.confirm_button.disabled = not (self.role and self.klass)

    async def refresh(self, interaction: discord.Interaction) -> None:
        self._sync_component_state()
        char = self.character
        embed = embeds.role_select_embed(
            self.raid,
            self.difficulty,
            self.candidate_slots,
            self.role,
            self.klass,
            category=self.category,
            skill_level=self.skill_level,
            character=char.character_name if char else None,
            item_level=char.item_level if char else None,
        )
        await interaction.response.edit_message(embed=embed, view=self)


class RoleSelect(discord.ui.Select):
    def __init__(self) -> None:
        options = [
            discord.SelectOption(label=f"{ROLE_EMOJI[r]} {r}", value=r) for r in ROLE_OPTIONS
        ]
        super().__init__(placeholder="🧑‍🤝‍🧑 역할 선택 (딜러 / 서포터)", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RoleSelectView = self.view  # type: ignore[assignment]
        view.role = self.values[0]
        # API로 미리 알아둔 직업이 새 역할에 속하면 유지, 아니면 다시 고르게 초기화
        prefill = view.character.character_class if view.character else None
        if prefill and prefill in classes_of(view.role):
            view.klass = prefill
        else:
            view.klass = None
        for opt in self.options:
            opt.default = opt.value == self.values[0]
        await view.refresh(interaction)


class ClassSelect(discord.ui.Select):
    def __init__(self) -> None:
        super().__init__(
            placeholder="🧑‍🎓 직업 선택 (역할을 먼저 선택하세요)",
            min_values=1,
            max_values=1,
            options=[discord.SelectOption(label="역할을 먼저 선택하세요", value="_none")],
            disabled=True,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RoleSelectView = self.view  # type: ignore[assignment]
        if self.values[0] == "_none":
            await interaction.response.defer()
            return
        view.klass = self.values[0]
        # 직업 select가 2개 이상 나뉘어 있을 수도 있어서(딜러 직업 25개 초과), 어느
        # select를 눌렀든 view.klass만 갱신하면 refresh() 안의 _sync_component_state()가
        # 모든 select의 선택 표시를 다시 정확하게 맞춰줍니다.
        await view.refresh(interaction)


async def publish_request(
    interaction: discord.Interaction,
    *,
    requester_id: int,
    raid: str,
    difficulty: str,
    candidate_slots: list[str],
    guild_id: int | None,
    origin_channel: discord.abc.MessageableChannel | None,
    category: str,
    skill_level: str,
    role: str,
    klass: str,
    character_name: str = "",
    item_level: float | None = None,
    disable_view: discord.ui.View | None = None,
) -> None:
    """요청을 채널에 올리고 store에 저장한 뒤, 작성 화면을 '거의 다 됐어요'로 바꿉니다.
    interaction은 이미 defer된 상태여야 합니다."""
    request = PartyRequest(
        id=new_request_id(),
        requester_id=requester_id,
        requester_name=str(interaction.user),
        requester_role=role,
        requester_class=klass,
        requester_character=character_name,
        requester_item_level=item_level,
        raid=raid,
        difficulty=difficulty,
        candidate_slots=candidate_slots,
        guild_id=guild_id,
        category=category,
        skill_level=skill_level,
    )

    target_channel = origin_channel
    if config.REQUEST_CHANNEL_ID:
        fetched = interaction.client.get_channel(config.REQUEST_CHANNEL_ID)
        if isinstance(fetched, (discord.TextChannel, discord.ForumChannel)):
            target_channel = fetched

    view_to_disable = disable_view
    if not isinstance(target_channel, (discord.TextChannel, discord.Thread, discord.ForumChannel)):
        if view_to_disable is not None:
            for item in view_to_disable.children:
                item.disabled = True
        await interaction.edit_original_response(
            content="❌ 요청을 올릴 채널을 찾지 못했어요. `.env`의 `REQUEST_CHANNEL_ID`를 확인해주세요.",
            embed=None,
            view=view_to_disable,
        )
        return

    request_view = RequestView(request.id, category=request.category, status=request.status)
    try:
        sent, channel_id = await post_request_message(target_channel, request, request_view)
    except discord.Forbidden:
        if view_to_disable is not None:
            for item in view_to_disable.children:
                item.disabled = True
        await interaction.edit_original_response(
            content=(
                f"❌ 봇이 <#{target_channel.id}> 채널에 메시지를 보낼 권한이 없어요.\n"
                "채널 편집 → 권한에서 봇 역할에 **채널 보기 / 메시지 보내기 / 임베드 링크**를 "
                "(포럼이면 **스레드 만들기**도) 허용해주세요. "
                "(요청 내용은 저장되지 않았으니, 권한을 고친 뒤 다시 시도해주세요.)"
            ),
            embed=None,
            view=view_to_disable,
        )
        return
    except discord.HTTPException as e:
        if view_to_disable is not None:
            for item in view_to_disable.children:
                item.disabled = True
        await interaction.edit_original_response(
            content=f"❌ 요청을 채널에 올리는 중 오류가 발생했어요: {e}",
            embed=None,
            view=view_to_disable,
        )
        return

    request.channel_id = channel_id
    request.message_id = sent.id
    store.add(request)

    similar = [
        r
        for r in store.find_similar_open(request.raid, request.difficulty, guild_id, request.category)
        if r.id != request.id
    ]

    if view_to_disable is not None:
        for item in view_to_disable.children:
            item.disabled = True
    await interaction.edit_original_response(
        embed=embeds.almost_done_embed(request, sent.jump_url, similar_count=len(similar)),
        view=view_to_disable,
    )


class RoleConfirmButton(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(label="완료 (요청 등록)", emoji="✅", style=discord.ButtonStyle.success, disabled=True)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RoleSelectView = self.view  # type: ignore[assignment]
        if not (view.role and view.klass):
            await interaction.response.send_message("역할과 직업을 모두 선택해주세요.", ephemeral=True)
            return

        # 아래에서 채널에 메시지를 보내는 등 네트워크 호출이 있어서 3초 안에 못 끝날 수 있습니다.
        # 그래서 무엇보다 먼저 "일단 받았어요"라고 응답부터 해둡니다 (안 그러면 디스코드가
        # "OOO 님이 적시에 응답하지 않았어요" 오류를 띄웁니다).
        await interaction.response.defer()
        char = view.character
        await publish_request(
            interaction,
            requester_id=view.requester_id,
            raid=view.raid,
            difficulty=view.difficulty,
            candidate_slots=view.candidate_slots,
            guild_id=view.guild_id,
            origin_channel=view.origin_channel,
            category=view.category,
            skill_level=view.skill_level or "",
            role=view.role,
            klass=view.klass,
            character_name=char.character_name if char else "",
            item_level=char.item_level if char else None,
            disable_view=view,
        )


# ---------------------------------------------------------------------------
# 4) 실제 요청 게시물의 딜러 참가 / 서포터 참가 / 참가 취소 / 레이드 완료 버튼
# ---------------------------------------------------------------------------

async def handle_join_role_click(interaction: discord.Interaction, request_id: str, role: str) -> None:
    """딜러 참가 / 서포터 참가 버튼의 공통 처리. 역할은 버튼으로 이미 정해졌으니
    직업만 고르면 되는 선택 메뉴를 띄웁니다."""
    req = store.get(request_id)
    blocked = join_block_message(req)
    if blocked:
        await interaction.response.send_message(blocked, ephemeral=True)
        return
    assert req is not None
    if interaction.user.id == req.requester_id:
        await interaction.response.send_message("본인이 등록한 요청이라 참가가 필요 없어요.", ephemeral=True)
        return
    if interaction.user.id in req.participant_ids:
        await interaction.response.send_message(
            "이미 참가 중이에요. 역할/직업을 바꾸고 싶으면 먼저 **참가 취소**를 누른 뒤 다시 참가해주세요.",
            ephemeral=True,
        )
        return

    max_size = party_size_of(req.raid)
    current_size = 1 + len(req.participant_ids)  # 1명은 요청자 본인
    if current_size >= max_size:
        await interaction.response.send_message(
            f"❌ **{req.raid}**는 최대 {max_size}인이라 정원이 다 찼어요. (현재 {current_size}/{max_size}명)",
            ephemeral=True,
        )
        return

    # 전체 인원과 별개로, 딜러/서포터 각각의 정원도 확인합니다. (예: 전체는 자리가
    # 있어도 딜러 자리가 이미 다 찼으면 딜러로는 참가할 수 없음)
    dealer_cap, support_cap = role_caps_of(req.raid)
    dealer_count, support_count = req.role_counts()
    role_count = support_count if role == "서포터" else dealer_count
    role_cap = support_cap if role == "서포터" else dealer_cap
    if role_count >= role_cap:
        await interaction.response.send_message(
            f"❌ **{req.raid}**는 {role} 정원이 다 찼어요. (현재 {role_count}/{role_cap}명)",
            ephemeral=True,
        )
        return

    if config.REQUIRE_VERIFIED_ROLE and not is_verified(interaction.user):
        await interaction.response.send_message(
            f"❌ 캐릭터 인증(**{config.VERIFIED_ROLE_NAME}**)이 완료된 유저만 참가할 수 있어요.",
            ephemeral=True,
        )
        return

    if config.lostark_api_configured():
        await begin_character_link(
            interaction,
            mode="join",
            category=req.category,
            request_id=request_id,
            join_role=role,
        )
        return

    class_view = JoinClassSelectView(request_id=request_id, user_id=interaction.user.id, role=role)
    await interaction.response.send_message(
        f"{ROLE_EMOJI.get(role, '')} **{role}**로 참가할 직업을 선택해주세요.",
        view=class_view,
        ephemeral=True,
    )


async def handle_leave_click(interaction: discord.Interaction, request_id: str) -> None:
    """참가 취소 버튼 처리."""
    req = store.get(request_id)
    if req is None:
        await interaction.response.send_message("요청 정보를 찾을 수 없어요.", ephemeral=True)
        return
    if interaction.user.id == req.requester_id:
        await interaction.response.send_message("본인이 등록한 요청이라 참가 취소할 수 없어요.", ephemeral=True)
        return
    if interaction.user.id not in req.participant_ids:
        await interaction.response.send_message("참가 중이 아니에요.", ephemeral=True)
        return

    req.participant_ids.remove(interaction.user.id)
    uid = str(interaction.user.id)
    req.participant_roles.pop(uid, None)
    req.participant_classes.pop(uid, None)
    req.participant_characters.pop(uid, None)
    req.participant_item_levels.pop(uid, None)
    store.update(req)
    await interaction.response.edit_message(
        embed=embeds.request_embed(req), view=request_view_for(req)
    )


class EditRequestModal(discord.ui.Modal):
    def __init__(self, req: PartyRequest) -> None:
        super().__init__(title="모집글 수정")
        self.request_id = req.id
        dates_text, times_text, note = edit_prefill_fields(req)
        self.dates_input = discord.ui.TextInput(
            label="날짜",
            placeholder="예: 12월 21일 (월)",
            default=dates_text[:400] or None,
            style=discord.TextStyle.paragraph,
            max_length=400,
        )
        self.time_input = discord.ui.TextInput(
            label="시간",
            placeholder="예: 21:00 또는 날짜마다 한 줄",
            default=times_text[:300] or None,
            style=discord.TextStyle.paragraph,
            max_length=300,
        )
        self.note_input = discord.ui.TextInput(
            label="메모",
            placeholder="선택 사항",
            default=note[:400] or None,
            style=discord.TextStyle.paragraph,
            required=False,
            max_length=400,
        )
        self.add_item(self.dates_input)
        self.add_item(self.time_input)
        self.add_item(self.note_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        req = store.get(self.request_id)
        if req is None:
            await interaction.response.send_message("요청 정보를 찾을 수 없어요.", ephemeral=True)
            return
        if interaction.user.id != req.requester_id:
            await interaction.response.send_message(
                "❌ 공격대 생성자만 수정할 수 있어요.", ephemeral=True
            )
            return
        if req.status == STATUS_DONE:
            await interaction.response.send_message(
                "이미 완료된 글은 수정할 수 없어요.", ephemeral=True
            )
            return

        result = apply_request_edit(
            req,
            self.dates_input.value,
            self.time_input.value,
            self.note_input.value or "",
        )
        if isinstance(result, str):
            await interaction.response.send_message(f"❌ {result}", ephemeral=True)
            return

        req.candidate_slots, req.note = result
        store.update(req)
        await interaction.response.defer(ephemeral=True)
        await refresh_request_message(interaction.client, req)
        await interaction.followup.send("✅ 모집글을 수정했어요.", ephemeral=True)


class RequestView(discord.ui.View):
    """모집중·모집마감 요청 1건당 하나씩 생성되는 View. custom_id에 request_id를 포함시켜
    봇이 재시작되어도 (on_ready에서 재등록하면) 버튼이 계속 동작합니다. {category} 완료 버튼은
    공격대 생성자만 누를 수 있고, 누르면 이 게시물엔 더 이상 버튼이 남지 않습니다."""

    def __init__(self, request_id: str, category: str = "레이드", status: str | None = None) -> None:
        super().__init__(timeout=None)
        self.request_id = request_id
        req = store.get(request_id)
        if status is None:
            status = req.status if req is not None else STATUS_OPEN
        if req is not None and req.category:
            category = req.category
        self.category = category
        self.status = status
        closed = status == STATUS_CLOSED
        self.join_dealer_button.custom_id = f"schoolparty:join_dealer:{request_id}"
        self.join_support_button.custom_id = f"schoolparty:join_support:{request_id}"
        self.leave_button.custom_id = f"schoolparty:leave:{request_id}"
        self.edit_button.custom_id = f"schoolparty:edit:{request_id}"
        self.close_button.custom_id = f"schoolparty:toggle_close:{request_id}"
        self.complete_button.custom_id = f"schoolparty:complete:{request_id}"
        self.complete_button.label = f"{category} 완료"
        self.delete_button.custom_id = f"schoolparty:delete:{request_id}"
        self.join_dealer_button.disabled = closed
        self.join_support_button.disabled = closed
        if closed:
            self.close_button.label = "모집 재개"
            self.close_button.emoji = "🔓"
        else:
            self.close_button.label = "모집 마감"
            self.close_button.emoji = "🔒"

    @discord.ui.button(label="딜러 참가", emoji="⚔️", style=discord.ButtonStyle.primary, row=0)
    async def join_dealer_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await handle_join_role_click(interaction, self.request_id, "딜러")

    @discord.ui.button(label="서포터 참가", emoji="🛡️", style=discord.ButtonStyle.success, row=0)
    async def join_support_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await handle_join_role_click(interaction, self.request_id, "서포터")

    @discord.ui.button(label="참가 취소", emoji="🚪", style=discord.ButtonStyle.secondary, row=0)
    async def leave_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await handle_leave_click(interaction, self.request_id)

    @discord.ui.button(label="수정", emoji="✏️", style=discord.ButtonStyle.secondary, row=1)
    async def edit_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        req = store.get(self.request_id)
        if req is None:
            await interaction.response.send_message("요청 정보를 찾을 수 없어요.", ephemeral=True)
            return
        if interaction.user.id != req.requester_id:
            await interaction.response.send_message(
                "❌ 공격대 생성자만 수정할 수 있어요.", ephemeral=True
            )
            return
        if req.status == STATUS_DONE:
            await interaction.response.send_message(
                "이미 완료된 글은 수정할 수 없어요.", ephemeral=True
            )
            return
        await interaction.response.send_modal(EditRequestModal(req))

    @discord.ui.button(label="모집 마감", emoji="🔒", style=discord.ButtonStyle.secondary, row=1)
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        req = store.get(self.request_id)
        if req is None:
            await interaction.response.send_message("요청 정보를 찾을 수 없어요.", ephemeral=True)
            return
        if interaction.user.id != req.requester_id:
            await interaction.response.send_message(
                "❌ 공격대 생성자만 모집 마감/재개를 할 수 있어요.", ephemeral=True
            )
            return
        next_status = toggle_recruit_status(req.status)
        if next_status is None:
            await interaction.response.send_message(
                f"이미 완료 처리된 {req.category}{josa(req.category, '이에요', '예요')}.",
                ephemeral=True,
            )
            return

        req.status = next_status
        store.update(req)
        await interaction.response.edit_message(
            embed=embeds.request_embed(req), view=request_view_for(req)
        )
        if next_status == STATUS_CLOSED:
            confirm = "🔒 모집을 마감했어요."
        else:
            confirm = "🔓 모집을 다시 열었어요."
        await interaction.followup.send(confirm, ephemeral=True)

    @discord.ui.button(label="레이드 완료", emoji="🏁", style=discord.ButtonStyle.danger, row=1)
    async def complete_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        req = store.get(self.request_id)
        if req is None:
            await interaction.response.send_message("요청 정보를 찾을 수 없어요.", ephemeral=True)
            return
        if interaction.user.id != req.requester_id:
            await interaction.response.send_message(
                f"❌ 공격대 생성자만 {req.category} 완료 처리를 할 수 있어요.", ephemeral=True
            )
            return
        if req.status == STATUS_DONE:
            await interaction.response.send_message(
                f"이미 완료 처리된 {req.category}{josa(req.category, '이에요', '예요')}.", ephemeral=True
            )
            return

        req.status = STATUS_DONE
        req.decided_by_id = interaction.user.id
        req.completed_at = datetime.now(config.KST).isoformat(timespec="seconds")
        store.update(req)

        # 참가자 기록(누가 어떤 역할/직업으로 참가했는지)은 store(requests.json)에
        # 그대로 남습니다. 게시물 자체는 채널을 깔끔하게 유지하기 위해 완료 즉시
        # 삭제합니다 (포럼이면 스레드 전체를 삭제).
        await interaction.response.defer()
        try:
            channel = interaction.channel
            if isinstance(channel, discord.Thread):
                await channel.delete()
            elif interaction.message is not None:
                await interaction.message.delete()
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

    @discord.ui.button(label="삭제", emoji="🗑️", style=discord.ButtonStyle.secondary, row=1)
    async def delete_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        req = store.get(self.request_id)
        if req is None:
            await interaction.response.send_message("요청 정보를 찾을 수 없어요.", ephemeral=True)
            return
        if interaction.user.id != req.requester_id:
            await interaction.response.send_message(
                "❌ 공격대 생성자만 삭제할 수 있어요.", ephemeral=True
            )
            return
        if req.status == STATUS_DONE:
            await interaction.response.send_message(
                "이미 완료된 글은 여기서 지우지 않아요.", ephemeral=True
            )
            return

        # 기록에서 먼저 빼야, 글 삭제가 실패해도 모집 목록에는 안 남습니다.
        store.remove(req.id)
        await interaction.response.defer()
        try:
            channel = interaction.channel
            if isinstance(channel, discord.Thread):
                await channel.delete()
            elif interaction.message is not None:
                await interaction.message.delete()
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass


# ---------------------------------------------------------------------------
# 5) API 연동 참가: 캐릭터 선택 후 역할·직업·아이템레벨을 반영해 참가 처리
# ---------------------------------------------------------------------------

async def finish_join_with_character(
    interaction: discord.Interaction,
    *,
    request_id: str,
    role: str,
    character: SiblingCharacter,
    select_view: discord.ui.View,
) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer()

    req = store.get(request_id)
    blocked = join_block_message(req)
    if blocked:
        for item in select_view.children:
            item.disabled = True
        await interaction.edit_original_response(
            content=blocked,
            view=select_view,
        )
        return

    derived = role_of(character.character_class)
    if derived != role:
        for item in select_view.children:
            item.disabled = True
        await interaction.edit_original_response(
            content=(
                f"❌ **{character.character_name}**({character.character_class})는 "
                f"**{role}**로 참가할 수 없어요."
            ),
            view=select_view,
        )
        return

    if not is_item_level_eligible(req.raid, req.difficulty, character.item_level):
        required = min_item_level_of(req.raid, req.difficulty)
        for item in select_view.children:
            item.disabled = True
        req_text = f"{required:.0f}" if required is not None else "?"
        await interaction.edit_original_response(
            content=(
                f"❌ **{character.character_name}** 아이템 레벨 {character.item_level:.0f}로는 "
                f"**{req.raid} {req.difficulty}**(최소 {req_text})에 입장할 수 없어요."
            ),
            view=select_view,
        )
        return

    if interaction.user.id not in req.participant_ids:
        max_size = party_size_of(req.raid)
        current_size = 1 + len(req.participant_ids)
        if current_size >= max_size:
            for item in select_view.children:
                item.disabled = True
            await interaction.edit_original_response(
                content=f"❌ 그 사이에 정원({max_size}명)이 다 찼어요. 다음 기회에 함께해요!",
                view=select_view,
            )
            return

        dealer_cap, support_cap = role_caps_of(req.raid)
        dealer_count, support_count = req.role_counts()
        role_count = support_count if role == "서포터" else dealer_count
        role_cap = support_cap if role == "서포터" else dealer_cap
        if role_count >= role_cap:
            for item in select_view.children:
                item.disabled = True
            await interaction.edit_original_response(
                content=f"❌ 그 사이에 **{role}** 정원({role_cap}명)이 다 찼어요. 다음 기회에 함께해요!",
                view=select_view,
            )
            return
        req.participant_ids.append(interaction.user.id)

    uid = str(interaction.user.id)
    req.participant_roles[uid] = role
    req.participant_classes[uid] = character.character_class
    req.participant_characters[uid] = character.character_name
    req.participant_item_levels[uid] = character.item_level
    store.update(req)

    await refresh_request_message(interaction.client, req)

    for item in select_view.children:
        item.disabled = True
    await interaction.edit_original_response(
        content=(
            f"✅ **{ROLE_EMOJI.get(role, '')} {role} · {character.character_class} · "
            f"{character.character_name} ({character.item_level:.0f})**로 참가했어요!"
        ),
        view=select_view,
    )


# ---------------------------------------------------------------------------
# 6) 딜러/서포터 참가 버튼을 눌렀을 때 뜨는, 직업만 고르면 되는 선택 메뉴
#    (역할은 이미 버튼으로 정해졌으니 직업 하나만 고르면 바로 참가됩니다.)
#    API 키가 없을 때만 사용합니다.
# ---------------------------------------------------------------------------

class JoinClassSelectView(discord.ui.View):
    def __init__(self, request_id: str, user_id: int, role: str) -> None:
        super().__init__(timeout=180)
        self.request_id = request_id
        self.user_id = user_id
        self.role = role
        # 디스코드 셀렉트는 옵션 25개까지만 가능해서, 직업이 25개를 넘는 역할(딜러)은
        # 여러 개의 select로 나눠서 보여줍니다.
        groups = class_option_groups(role)
        n = len(groups)
        for i, group in enumerate(groups):
            suffix = f" ({i + 1}/{n})" if n > 1 else ""
            self.add_item(JoinClassOnlySelect(role, group, suffix))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("본인만 조작할 수 있어요.", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True


class JoinClassOnlySelect(discord.ui.Select):
    def __init__(self, role: str, class_options: list[str] | None = None, label_suffix: str = "") -> None:
        source = class_options if class_options is not None else classes_of(role)
        options = [discord.SelectOption(label=c, value=c) for c in source]
        super().__init__(
            placeholder=f"🧑‍🎓 {role} 직업 선택{label_suffix}", min_values=1, max_values=1, options=options
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        # 원본 게시물을 다시 불러와 수정하는 네트워크 호출이 있어 3초를 넘길 수 있으므로,
        # 다른 작업을 하기 전에 먼저 응답부터 확보해둡니다.
        await interaction.response.defer()

        view: JoinClassSelectView = self.view  # type: ignore[assignment]
        klass = self.values[0]

        req = store.get(view.request_id)

        blocked = join_block_message(req)
        if blocked:
            for item in view.children:
                item.disabled = True
            await interaction.edit_original_response(content=blocked, view=view)
            return

        # 선택 메뉴가 떠 있는 동안 다른 사람이 먼저 정원을 채웠을 수도 있으니 다시 확인합니다.
        if interaction.user.id not in req.participant_ids:
            max_size = party_size_of(req.raid)
            current_size = 1 + len(req.participant_ids)
            if current_size >= max_size:
                for item in view.children:
                    item.disabled = True
                await interaction.edit_original_response(
                    content=f"❌ 그 사이에 정원({max_size}명)이 다 찼어요. 다음 기회에 함께해요!",
                    view=view,
                )
                return

            # 전체 정원과 별개로, 그 사이 딜러/서포터 각각의 정원이 찼는지도 다시 확인합니다.
            dealer_cap, support_cap = role_caps_of(req.raid)
            dealer_count, support_count = req.role_counts()
            role_count = support_count if view.role == "서포터" else dealer_count
            role_cap = support_cap if view.role == "서포터" else dealer_cap
            if role_count >= role_cap:
                for item in view.children:
                    item.disabled = True
                await interaction.edit_original_response(
                    content=f"❌ 그 사이에 **{view.role}** 정원({role_cap}명)이 다 찼어요. 다음 기회에 함께해요!",
                    view=view,
                )
                return

        if interaction.user.id not in req.participant_ids:
            req.participant_ids.append(interaction.user.id)
        req.participant_roles[str(interaction.user.id)] = view.role
        req.participant_classes[str(interaction.user.id)] = klass
        store.update(req)

        await refresh_request_message(interaction.client, req)

        for item in view.children:
            item.disabled = True
        await interaction.edit_original_response(
            content=f"✅ **{ROLE_EMOJI.get(view.role, '')} {view.role} · {klass}**로 참가했어요!", view=view
        )
