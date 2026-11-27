# tests/test_raid_filter.py
# 아이템 레벨 기반 레이드/난이도 필터 (이벤트 레이드는 now 모킹)

from __future__ import annotations

import unittest
from datetime import datetime

from config import KST
from raids import (
    available_raid_names_for_item_level,
    difficulties_for_item_level,
    min_item_level_of,
)
from store import PartyRequest


class MinItemLevelTests(unittest.TestCase):
    def test_known_and_unknown(self) -> None:
        self.assertEqual(min_item_level_of("4막: 파멸의 성채", "노말"), 1700)
        self.assertEqual(min_item_level_of("4막: 파멸의 성채", "하드"), 1720)
        self.assertIsNone(min_item_level_of("없는레이드", "노말"))


class DifficultiesForItemLevelTests(unittest.TestCase):
    def test_filters_by_min(self) -> None:
        self.assertEqual(
            difficulties_for_item_level("4막: 파멸의 성채", 1699),
            [],
        )
        self.assertEqual(
            difficulties_for_item_level("4막: 파멸의 성채", 1700),
            ["노말"],
        )
        self.assertEqual(
            difficulties_for_item_level("4막: 파멸의 성채", 1720),
            ["노말", "하드"],
        )

    def test_abyss_stages(self) -> None:
        self.assertEqual(
            difficulties_for_item_level("지평의 성당", 1710),
            ["1단계"],
        )
        self.assertEqual(
            difficulties_for_item_level("지평의 성당", 1750),
            ["1단계", "2단계", "3단계"],
        )


class AvailableRaidNamesForItemLevelTests(unittest.TestCase):
    def test_excludes_expired_events_and_low_ilvl(self) -> None:
        # 이벤트 레이드가 아직 열려 있는 시점
        during = datetime(2026, 10, 1, 12, 0, tzinfo=KST)
        names_high = available_raid_names_for_item_level(1780, now=during)
        self.assertIn("(이벤트) 3막 익스트림", names_high)
        self.assertIn("4막: 파멸의 성채", names_high)

        names_low = available_raid_names_for_item_level(1690, now=during)
        self.assertEqual(names_low, [])

        # 종막 익스트림만 남은 구간 이후 — 둘 다 마감
        after = datetime(2026, 11, 20, 12, 0, tzinfo=KST)
        names_after = available_raid_names_for_item_level(1780, now=after)
        self.assertNotIn("(이벤트) 3막 익스트림", names_after)
        self.assertNotIn("(이벤트) 종막 익스트림", names_after)
        self.assertIn("종막: 최후의 날", names_after)


class PartyRequestCompatTests(unittest.TestCase):
    def test_from_dict_without_new_fields(self) -> None:
        legacy = {
            "id": "1",
            "requester_id": 1,
            "requester_name": "u",
            "raid": "4막: 파멸의 성채",
            "difficulty": "노말",
            "candidate_slots": ["1월 1일 (목): 21시"],
        }
        req = PartyRequest.from_dict(legacy)
        self.assertEqual(req.requester_character, "")
        self.assertIsNone(req.requester_item_level)
        self.assertEqual(req.participant_characters, {})
        self.assertEqual(req.participant_item_levels, {})


if __name__ == "__main__":
    unittest.main()
