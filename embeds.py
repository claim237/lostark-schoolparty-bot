# embeds.py
# 봇이 보여주는 embed 메시지들을 모아둔 파일입니다.

from __future__ import annotations

import discord

import config
from raids import party_size_of, role_caps_of
from store import PartyRequest

MISSELECTED = "미선택"


def panel_embed(category: str = "레이드") -> discord.Embed:
    """스크린샷 1번과 같은 안내용 고정 패널 embed. category로 "레이드"/"학원팟" 등
    패널마다 다른 단어를 넣을 수 있습니다."""
    embed = discord.Embed(
        title=f"📋 {category} 요청",
        # 제목과 본문 사이에 한 줄 띄우기: 완전히 빈 줄은 디스코드가 지워버릴 수 있어서
        # zero-width space로 된 줄을 넣어 안전하게 여백을 만듭니다.
        description=f"​\n📋 **{category} 요청하기** 버튼을 눌러 요청을 등록하세요.\n​",
        color=discord.Color.blurple(),
    )
    lines = []
    if config.REQUIRE_VERIFIED_ROLE:
        lines.append("• 캐릭터 인증(인증O)이 완료된 유저만 요청 가능합니다.")
    if config.lostark_api_configured():
        lines.append(
            f"• {category}요청하기 - 캐릭터명 입력 - 원정대 캐릭터 선택 - "
            f"{category}/난이도(아이템 레벨 가능분)/숙련도/날짜 - 시간입력 - ★[완료]!★"
        )
    else:
        lines.append(
            f"• {category}요청하기 - {category}/난이도/날짜 선택 - 시간입력 - 딜러/서폿 선택 - "
            "직업선택 - ★[완료]까지 눌러주셔야 신청 완료됩니다!★"
        )
    if category == "학원팟":
        # 학원팟 패널은 아래 "학원팟 또는 숙제팟 노쇼..." 문구가 노쇼 안내를 겸하기 때문에,
        # 레이드 패널에만 있는 일반 노쇼 문구는 중복이라 뺍니다.
        lines += [
            "",
            "• 학원팟 진행시 최소~최대 전투력 제한, 최소시간제한(1만찬이상 진행) 등의 "
            "제한이 있을 수 있습니다.",
            "",
            "• 학원팟 또는 숙제팟 노쇼, 지각 시 불이익이 있을 수 있습니다.",
        ]
    else:
        lines += [
            "",
            "• 노쇼, 지각 시 불이익이 있을 수 있습니다.",
        ]
    embed.add_field(name="안내", value="\n".join(lines), inline=False)
    return embed


def builder_embed(
    raid: str | None,
    difficulty: str | None,
    dates: list[str],
    category: str = "레이드",
    skill_level: str | None = None,
    character: str | None = None,
    item_level: float | None = None,
    klass: str | None = None,
) -> discord.Embed:
    """스크린샷 2번과 같은, 요청을 만드는 중인 사용자에게 보여주는 진행 상태 embed."""
    embed = discord.Embed(title=f"📋 {category} 요청", color=discord.Color.blurple())
    embed.add_field(name=f"⚔️ {category}", value=raid or MISSELECTED, inline=True)
    embed.add_field(name="🎯 난이도", value=difficulty or MISSELECTED, inline=True)
    embed.add_field(name="🧠 숙련도", value=skill_level or MISSELECTED, inline=True)
    # Discord는 빈 문자열 필드를 거부하므로 zero-width space로 줄바꿈용 여백을 만듭니다.
    embed.add_field(name="​", value="​", inline=False)

    if dates:
        date_lines = "\n".join(f"• {d}" for d in dates)
    else:
        date_lines = MISSELECTED
    embed.add_field(name="📅 날짜", value=date_lines, inline=False)

    if character or klass or item_level is not None:
        parts: list[str] = []
        if character:
            parts.append(character)
        if klass:
            parts.append(klass)
        if item_level is not None:
            parts.append(f"아이템 {item_level:.0f}")
        embed.add_field(name="🧙 캐릭터", value=" · ".join(parts) or MISSELECTED, inline=False)

    if raid and difficulty and skill_level and dates:
        embed.set_footer(text="모두 선택되었습니다. ▶ 다음 버튼을 눌러 시간을 입력하세요.")
    else:
        embed.set_footer(text="모두 선택 후 ▶ 다음 버튼을 눌러 시간을 입력하세요.")
    return embed


ROLE_EMOJI = {
    "딜러": "⚔️",
    "서포터": "🛡️",
}


def _fmt_role_class(
    role: str,
    klass: str = "",
    character: str = "",
    item_level: float | None = None,
) -> str:
    """"⚔️ 딜러 · 배틀마스터 · 캐릭명 (1670.0)" 형식으로 역할/직업/캐릭터를 합칩니다."""
    if not role:
        return MISSELECTED
    label = f"{ROLE_EMOJI.get(role, '')} {role}".strip()
    if klass:
        label += f" · {klass}"
    if character:
        label += f" · {character}"
    if item_level is not None:
        label += f" ({item_level:.0f})"
    return label


def role_select_embed(
    raid: str,
    difficulty: str,
    dates: list[str],
    role: str | None = None,
    klass: str | None = None,
    category: str = "레이드",
    skill_level: str | None = None,
    character: str | None = None,
    item_level: float | None = None,
) -> discord.Embed:
    """시간 입력까지 끝낸 뒤, 마지막으로 역할(딜러/서포터)과 직업을 고르라고 보여주는 embed."""
    embed = discord.Embed(
        title="🧑‍🤝‍🧑 역할 · 직업 선택",
        description="마지막으로 본인이 참여할 역할과 직업을 선택해주세요.",
        color=discord.Color.blurple(),
    )
    embed.add_field(name=f"⚔️ {category}", value=raid, inline=True)
    embed.add_field(name="🎯 난이도", value=difficulty, inline=True)
    embed.add_field(name="🧠 숙련도", value=skill_level or MISSELECTED, inline=True)
    embed.add_field(name="​", value="​", inline=False)
    date_lines = "\n".join(f"• {d}" for d in dates)
    embed.add_field(name="📅 희망 일정", value=date_lines or MISSELECTED, inline=False)
    embed.add_field(
        name="🧑‍🤝‍🧑 역할 / 직업",
        value=_fmt_role_class(role or "", klass or "", character or "", item_level),
        inline=False,
    )
    if role and klass:
        embed.set_footer(text="모두 선택되었습니다. ▶ 완료 버튼을 눌러 요청을 등록하세요.")
    else:
        embed.set_footer(text="역할을 먼저 고르면 그 역할의 직업 목록이 떠요. 둘 다 고른 뒤 완료를 눌러주세요.")
    return embed


def almost_done_embed(req: PartyRequest, jump_url: str, similar_count: int = 0) -> discord.Embed:
    """역할·직업까지 다 고른 뒤 보여주는 '거의 다 됐어요' 최종 확인 embed."""
    embed = discord.Embed(
        title="🎉 거의 다 됐어요! 요청이 등록되었어요",
        color=discord.Color.green(),
    )
    embed.add_field(name=f"⚔️ {req.category}", value=req.raid, inline=True)
    embed.add_field(name="🎯 난이도", value=req.difficulty, inline=True)
    embed.add_field(name="🧠 숙련도", value=req.skill_level or MISSELECTED, inline=True)
    embed.add_field(
        name="🧑‍🤝‍🧑 역할 / 직업",
        value=_fmt_role_class(
            req.requester_role,
            req.requester_class,
            req.requester_character,
            req.requester_item_level,
        ),
        inline=True,
    )
    date_lines = "\n".join(f"• {s}" for s in req.candidate_slots)
    embed.add_field(name="📅 희망 일정", value=date_lines or MISSELECTED, inline=False)

    footer = f"{jump_url} 에서 확인할 수 있어요."
    if similar_count:
        footer_text = (
            f"같은 {req.category}/난이도로 모집중인 요청이 이미 {similar_count}건 있어요. "
            "다음엔 참가 버튼으로 합류하는 것도 고려해보세요!"
        )
        embed.add_field(name="💡 참고", value=footer_text, inline=False)
    embed.add_field(name="🔗 바로가기", value=jump_url, inline=False)
    return embed


STATUS_COLOR = {
    "모집중": discord.Color.orange(),
    "모집마감": discord.Color.dark_grey(),
    "완료": discord.Color.green(),
}

STATUS_EMOJI = {
    "모집중": "🙋",
    "모집마감": "🔒",
    "완료": "🏁",
}


def request_embed(req: PartyRequest) -> discord.Embed:
    """실제로 채널(또는 포럼 게시글)에 올라가는 레이드 요청 embed. 공격대 생성자가
    직접 참가자를 받다가, 레이드가 끝나면 본인이 레이드 완료 버튼을 눌러 마무리합니다."""
    max_size = party_size_of(req.raid)
    current_size = 1 + len(req.participant_ids)  # 요청자 본인 포함
    dealer_cap, support_cap = role_caps_of(req.raid)
    dealer_count, support_count = req.role_counts()

    # 제목에 레이드/난이도와 함께 첫 희망 일정까지 보여줍니다.
    if req.candidate_slots:
        date_part = req.candidate_slots[0] + (" 등" if len(req.candidate_slots) > 1 else "")
    else:
        date_part = ""
    title = f"{STATUS_EMOJI.get(req.status, '')} [{req.difficulty}]"
    if req.skill_level:
        title += f" {req.skill_level}"
    title += f" {req.raid}"
    if date_part:
        title += f" · {date_part}"

    # 참여자를 딜러/서포터로 나눠서, 사람마다 멘션 줄 다음에 직업 줄을 내려 씁니다.
    # (요청자 본인도 포함)
    dealers: list[str] = []
    supporters: list[str] = []

    def _bucket(
        uid: int,
        role: str,
        klass: str,
        character: str = "",
        item_level: float | None = None,
    ) -> None:
        detail_parts: list[str] = []
        if klass:
            detail_parts.append(klass)
        if character:
            detail_parts.append(character)
        if item_level is not None:
            detail_parts.append(f"{item_level:.0f}")
        detail = " · ".join(detail_parts)
        entry = f"<@{uid}>" + (f"\n　{detail}" if detail else "")
        (supporters if role == "서포터" else dealers).append(entry)

    _bucket(
        req.requester_id,
        req.requester_role,
        req.requester_class,
        req.requester_character,
        req.requester_item_level,
    )
    for pid in req.participant_ids:
        key = str(pid)
        _bucket(
            pid,
            req.participant_roles.get(key, ""),
            req.participant_classes.get(key, ""),
            req.participant_characters.get(key, ""),
            req.participant_item_levels.get(key),
        )

    lines: list[str] = [
        f"공격대 생성자 : <@{req.requester_id}>",
    ]
    if req.skill_level:
        lines.append(f"🧠 숙련도: {req.skill_level}")
    lines += [
        "",
        f"🙋 전체 인원 {current_size}/{max_size}명",
        f"⚔️ 딜러 {dealer_count}/{dealer_cap}명 · 🛡️ 서포터 {support_count}/{support_cap}명 · 상태: {req.status}",
    ]
    if req.status == "모집마감":
        lines.append("🔒 모집이 마감되어 새 참가는 받지 않아요.")

    if req.status != "완료":
        # 완료되면 더 이상 일정 조율이 필요 없으니, 모집중·모집마감일 때만 후보 목록을 보여줍니다.
        lines += ["", "📅 희망 일정 (후보)"]
        lines += [f"• {s}" for s in req.candidate_slots] or [MISSELECTED]

    if req.note:
        lines += ["", "📝 메모", *req.note.split("\n")]

    lines += ["", f"⚔️ 딜러 ({len(dealers)}/{dealer_cap}명)"]
    if dealers:
        for i, entry in enumerate(dealers):
            if i:
                lines.append("")
            lines += entry.split("\n")
    else:
        lines.append("아직 없음")

    lines += ["", f"🛡️ 서포터 ({len(supporters)}/{support_cap}명)"]
    if supporters:
        for i, entry in enumerate(supporters):
            if i:
                lines.append("")
            lines += entry.split("\n")
    else:
        lines.append("아직 없음")

    description = "\n".join(lines)

    embed = discord.Embed(
        title=title,
        description=description,
        color=STATUS_COLOR.get(req.status, discord.Color.blurple()),
    )

    return embed
