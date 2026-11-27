from __future__ import annotations

import unittest

from store import PartyRequest


class PartyRequestCharacterFieldsTests(unittest.TestCase):
    def test_old_dict_loads(self) -> None:
        raw = {
            "id": "1",
            "requester_id": 1,
            "requester_name": "u",
            "raid": "종막: 최후의 날",
            "difficulty": "노말",
            "candidate_slots": ["3월 1일 (토): 21시"],
        }
        req = PartyRequest.from_dict(raw)
        self.assertEqual(req.requester_character, "")
        self.assertIsNone(req.requester_item_level)
        self.assertEqual(req.participant_characters, {})
        self.assertEqual(req.participant_item_levels, {})

    def test_round_trip(self) -> None:
        req = PartyRequest(
            id="2",
            requester_id=2,
            requester_name="u2",
            raid="지평의 성당",
            difficulty="1단계",
            candidate_slots=[],
            requester_character="테스트",
            requester_item_level=1700.0,
            participant_characters={"3": "참가캐"},
            participant_item_levels={"3": 1710.0},
        )
        again = PartyRequest.from_dict(req.to_dict())
        self.assertEqual(again.requester_character, "테스트")
        self.assertEqual(again.requester_item_level, 1700.0)
        self.assertEqual(again.participant_characters["3"], "참가캐")
        self.assertEqual(again.participant_item_levels["3"], 1710.0)


if __name__ == "__main__":
    unittest.main()
