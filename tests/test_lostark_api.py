# tests/test_lostark_api.py
# lostark_api 순수 파서/검증 (네트워크 없음)

from __future__ import annotations

import unittest

from lostark_api import (
    LostArkBadName,
    SiblingCharacter,
    parse_item_level,
    parse_siblings,
    validate_character_name,
)


class ParseItemLevelTests(unittest.TestCase):
    def test_comma_string(self) -> None:
        self.assertEqual(parse_item_level("1,635.83"), 1635.83)

    def test_plain_string(self) -> None:
        self.assertEqual(parse_item_level("1700"), 1700.0)

    def test_numeric(self) -> None:
        self.assertEqual(parse_item_level(1720), 1720.0)
        self.assertEqual(parse_item_level(1720.5), 1720.5)

    def test_none_and_invalid(self) -> None:
        self.assertIsNone(parse_item_level(None))
        self.assertIsNone(parse_item_level(""))
        self.assertIsNone(parse_item_level("abc"))


class ParseSiblingsTests(unittest.TestCase):
    def test_valid_payload(self) -> None:
        payload = [
            {
                "ServerName": "니나브",
                "CharacterName": "테스트캐릭",
                "CharacterClassName": "배틀마스터",
                "ItemAvgLevel": "1,700.50",
            },
            {
                "ServerName": "니나브",
                "CharacterName": "서폿캐릭",
                "CharacterClassName": "바드",
                "ItemAvgLevel": "1680",
            },
        ]
        result = parse_siblings(payload)
        self.assertEqual(len(result), 2)
        self.assertEqual(
            result[0],
            SiblingCharacter("니나브", "테스트캐릭", "배틀마스터", 1700.50),
        )
        self.assertEqual(result[1].item_level, 1680.0)

    def test_skips_invalid_and_tolerates_junk(self) -> None:
        payload = [
            {"CharacterName": "", "ItemAvgLevel": "1700"},
            {"CharacterName": "만유효", "ItemAvgLevel": "not-a-number"},
            "not-a-dict",
            {
                "CharacterName": "정상",
                "CharacterClassName": "바드",
                "ServerName": "아브렐슈드",
                "ItemAvgLevel": "1,710.00",
            },
        ]
        result = parse_siblings(payload)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].character_name, "정상")

    def test_falls_back_to_max_level_and_sorts(self) -> None:
        payload = [
            {
                "ServerName": "루페온",
                "CharacterName": "낮은캐릭",
                "CharacterClassName": "바드",
                "ItemAvgLevel": "1,600.00",
            },
            {
                "ServerName": "루페온",
                "CharacterName": "높은캐릭",
                "CharacterClassName": "버서커",
                "ItemAvgLevel": None,
                "ItemMaxLevel": "1,720.00",
            },
            {
                "CharacterName": "직업없음",
                "CharacterClassName": "",
                "ItemAvgLevel": "1,800.00",
            },
        ]
        result = parse_siblings(payload)
        self.assertEqual([c.character_name for c in result], ["높은캐릭", "낮은캐릭"])
        self.assertEqual(result[0].item_level, 1720.0)

    def test_non_list_payload(self) -> None:
        self.assertEqual(parse_siblings(None), [])
        self.assertEqual(parse_siblings({"CharacterName": "x"}), [])


class ValidateCharacterNameTests(unittest.TestCase):
    def test_ok(self) -> None:
        self.assertEqual(validate_character_name(" 테스트캐릭 "), "테스트캐릭")
        self.assertEqual(validate_character_name("Abc_12-"), "Abc_12-")

    def test_bad(self) -> None:
        with self.assertRaises(LostArkBadName):
            validate_character_name("a")
        with self.assertRaises(LostArkBadName):
            validate_character_name("열세글자가넘는긴이름이다아")  # 13자
        with self.assertRaises(LostArkBadName):
            validate_character_name("공 백")
        with self.assertRaises(LostArkBadName):
            validate_character_name("특수!")


if __name__ == "__main__":
    unittest.main()
