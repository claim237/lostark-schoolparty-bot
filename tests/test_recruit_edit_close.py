from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta

import discord

import store as store_mod
from config import KST
from embeds import STATUS_COLOR, STATUS_EMOJI, request_embed
from store import (
    STATUS_CLOSED,
    STATUS_DONE,
    STATUS_OPEN,
    PartyRequest,
    RequestStore,
    toggle_recruit_status,
)
from views import (
    EditRequestModal,
    RequestView,
    apply_request_edit,
    edit_prefill_fields,
    format_date_label,
    join_block_message,
    request_thread_title,
)


def _req(**overrides) -> PartyRequest:
    data = dict(
        id="req-1",
        requester_id=10,
        requester_name="host",
        raid="종막: 최후의 날",
        difficulty="노말",
        candidate_slots=["12월 22일 (화): 21시 이후"],
        category="레이드",
        skill_level="숙련",
    )
    data.update(overrides)
    return PartyRequest(**data)


class StorePersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig = store_mod.DATA_FILE
        store_mod.DATA_FILE = os.path.join(self._tmpdir.name, "requests.json")
        self.store = RequestStore()

    def tearDown(self) -> None:
        store_mod.DATA_FILE = self._orig
        self._tmpdir.cleanup()

    def test_legacy_json_loads_as_open(self) -> None:
        legacy = {
            "id": "old-1",
            "requester_id": 1,
            "requester_name": "u",
            "raid": "종막: 최후의 날",
            "difficulty": "노말",
            "candidate_slots": ["3월 1일 (토): 21시"],
        }
        req = PartyRequest.from_dict(legacy)
        self.assertEqual(req.status, STATUS_OPEN)
        self.store.add(req)
        loaded = RequestStore()
        again = loaded.get("old-1")
        self.assertIsNotNone(again)
        self.assertEqual(again.status, STATUS_OPEN)
        self.assertEqual(again.note, "")

    def test_open_requests_include_closed_but_similar_does_not(self) -> None:
        open_req = _req(id="open", status=STATUS_OPEN, guild_id=1)
        closed_req = _req(id="closed", status=STATUS_CLOSED, guild_id=1)
        done_req = _req(id="done", status=STATUS_DONE, guild_id=1)
        self.store.add(open_req)
        self.store.add(closed_req)
        self.store.add(done_req)

        open_ids = {r.id for r in self.store.open_requests()}
        self.assertEqual(open_ids, {"open", "closed"})

        similar_ids = {
            r.id
            for r in self.store.find_similar_open("종막: 최후의 날", "노말", 1, "레이드")
        }
        self.assertEqual(similar_ids, {"open"})

    def test_closed_status_round_trip(self) -> None:
        req = _req(status=STATUS_CLOSED, note="메모")
        self.store.add(req)
        loaded = RequestStore().get(req.id)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.status, STATUS_CLOSED)
        self.assertEqual(loaded.note, "메모")


class ToggleAndJoinGuardTests(unittest.TestCase):
    def test_toggle_between_open_and_closed(self) -> None:
        self.assertEqual(toggle_recruit_status(STATUS_OPEN), STATUS_CLOSED)
        self.assertEqual(toggle_recruit_status(STATUS_CLOSED), STATUS_OPEN)
        self.assertIsNone(toggle_recruit_status(STATUS_DONE))

    def test_join_blocked_when_closed_or_done(self) -> None:
        self.assertIsNone(join_block_message(_req(status=STATUS_OPEN)))
        self.assertIn("마감", join_block_message(_req(status=STATUS_CLOSED)) or "")
        self.assertIn("완료", join_block_message(_req(status=STATUS_DONE)) or "")
        self.assertIsNotNone(join_block_message(None))


class EmbedAndTitleTests(unittest.TestCase):
    def test_closed_embed_uses_lock_emoji_and_grey(self) -> None:
        req = _req(status=STATUS_CLOSED)
        embed = request_embed(req)
        self.assertEqual(STATUS_EMOJI[STATUS_CLOSED], "🔒")
        self.assertTrue(embed.title.startswith("🔒"))
        self.assertEqual(embed.color, STATUS_COLOR[STATUS_CLOSED])
        self.assertEqual(embed.color, discord.Color.dark_grey())
        self.assertIn("상태: 모집마감", embed.description or "")
        self.assertIn("새 참가는 받지 않아요", embed.description or "")
        self.assertIn("희망 일정", embed.description or "")

    def test_open_embed_keeps_recruiting_marker(self) -> None:
        embed = request_embed(_req(status=STATUS_OPEN))
        self.assertTrue(embed.title.startswith("🙋"))
        self.assertEqual(embed.color, discord.Color.orange())

    def test_thread_title_includes_first_slot(self) -> None:
        req = _req(candidate_slots=["12월 22일 (화): 21:00", "12월 23일 (수): 21:00"])
        title = request_thread_title(req)
        self.assertIn("[노말]", title)
        self.assertIn("숙련", title)
        self.assertIn("종막: 최후의 날", title)
        self.assertIn("12월 22일 (화): 21:00", title)


class EditModalValidationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 21, 18, 0, tzinfo=KST)
        today = self.now.date()
        tomorrow = today + timedelta(days=1)
        self.today_label = format_date_label(today.isoformat())
        self.tomorrow_label = format_date_label(tomorrow.isoformat())
        self.req = _req(
            candidate_slots=[f"{self.today_label}: 21시 이후"],
            note="기존 메모",
        )

    async def test_prefill_uses_current_dates_time_and_note(self) -> None:
        dates, times, note = edit_prefill_fields(self.req)
        self.assertEqual(dates, self.today_label)
        self.assertEqual(times, "21시 이후")
        self.assertEqual(note, "기존 메모")
        modal = EditRequestModal(self.req)
        self.assertEqual(modal.dates_input.default, self.today_label)
        self.assertEqual(modal.time_input.default, "21시 이후")
        self.assertEqual(modal.note_input.default, "기존 메모")

    def test_memo_only_keeps_unchanged_freeform_schedule(self) -> None:
        dates, times, _ = edit_prefill_fields(self.req)
        result = apply_request_edit(self.req, dates, times, "새 메모", now=self.now)
        self.assertEqual(result, (self.req.candidate_slots, "새 메모"))

    def test_memo_only_allows_dates_already_outside_window(self) -> None:
        past = _req(candidate_slots=["1월 1일 (목): 21시"], note="")
        dates, times, _ = edit_prefill_fields(past)
        result = apply_request_edit(past, dates, times, "메모만", now=self.now)
        self.assertEqual(result, (past.candidate_slots, "메모만"))

    def test_changed_time_requires_hhmm_and_future_kst(self) -> None:
        dates, _, _ = edit_prefill_fields(self.req)
        bad = apply_request_edit(self.req, dates, "저녁", "메모", now=self.now)
        self.assertIsInstance(bad, str)
        self.assertIn("HH:MM", bad)

        past_time = apply_request_edit(self.req, dates, "17:00", "메모", now=self.now)
        self.assertIsInstance(past_time, str)

        ok = apply_request_edit(self.req, dates, "21:00", "메모", now=self.now)
        self.assertEqual(ok, ([f"{self.today_label}: 21:00"], "메모"))

    def test_changed_dates_accept_iso_and_keep_freeform_time_if_time_unchanged(self) -> None:
        _, times, _ = edit_prefill_fields(self.req)
        tomorrow_iso = (self.now.date() + timedelta(days=1)).isoformat()
        result = apply_request_edit(self.req, tomorrow_iso, times, "메모", now=self.now)
        self.assertEqual(result, ([f"{self.tomorrow_label}: 21시 이후"], "메모"))

    def test_rejects_unknown_or_too_many_dates(self) -> None:
        _, times, _ = edit_prefill_fields(self.req)
        bad = apply_request_edit(self.req, "13월 40일", times, "", now=self.now)
        self.assertIsInstance(bad, str)
        too_many = "\n".join(
            format_date_label((self.now.date() + timedelta(days=i)).isoformat())
            for i in range(6)
        )
        overflow = apply_request_edit(self.req, too_many, times, "", now=self.now)
        self.assertIsInstance(overflow, str)


class RequestViewStateTests(unittest.IsolatedAsyncioTestCase):
    def _buttons(self, view: RequestView) -> dict[str, discord.ui.Button]:
        return {item.custom_id: item for item in view.children if isinstance(item, discord.ui.Button)}

    async def test_open_view_layout_and_custom_ids(self) -> None:
        view = RequestView("abc", category="학원팟", status=STATUS_OPEN)
        buttons = self._buttons(view)
        self.assertEqual(
            set(buttons),
            {
                "schoolparty:join_dealer:abc",
                "schoolparty:join_support:abc",
                "schoolparty:leave:abc",
                "schoolparty:edit:abc",
                "schoolparty:toggle_close:abc",
                "schoolparty:complete:abc",
                "schoolparty:delete:abc",
            },
        )
        self.assertEqual(buttons["schoolparty:join_dealer:abc"].row, 0)
        self.assertEqual(buttons["schoolparty:join_support:abc"].row, 0)
        self.assertEqual(buttons["schoolparty:leave:abc"].row, 0)
        self.assertEqual(buttons["schoolparty:edit:abc"].row, 1)
        self.assertEqual(buttons["schoolparty:toggle_close:abc"].row, 1)
        self.assertEqual(buttons["schoolparty:complete:abc"].row, 1)
        self.assertEqual(buttons["schoolparty:delete:abc"].row, 1)
        self.assertFalse(buttons["schoolparty:join_dealer:abc"].disabled)
        self.assertFalse(buttons["schoolparty:join_support:abc"].disabled)
        self.assertEqual(buttons["schoolparty:toggle_close:abc"].label, "모집 마감")
        self.assertEqual(buttons["schoolparty:complete:abc"].label, "학원팟 완료")
        self.assertEqual(buttons["schoolparty:edit:abc"].label, "수정")
        self.assertEqual(buttons["schoolparty:delete:abc"].label, "삭제")

    async def test_closed_view_disables_join_and_shows_reopen(self) -> None:
        view = RequestView("abc", category="레이드", status=STATUS_CLOSED)
        buttons = self._buttons(view)
        self.assertTrue(buttons["schoolparty:join_dealer:abc"].disabled)
        self.assertTrue(buttons["schoolparty:join_support:abc"].disabled)
        self.assertFalse(buttons["schoolparty:leave:abc"].disabled)
        self.assertFalse(buttons["schoolparty:edit:abc"].disabled)
        self.assertFalse(buttons["schoolparty:complete:abc"].disabled)
        self.assertFalse(buttons["schoolparty:delete:abc"].disabled)
        self.assertEqual(buttons["schoolparty:toggle_close:abc"].label, "모집 재개")
        self.assertEqual(str(buttons["schoolparty:toggle_close:abc"].emoji), "🔓")
        self.assertEqual(buttons["schoolparty:complete:abc"].label, "레이드 완료")


if __name__ == "__main__":
    unittest.main()
