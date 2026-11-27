# tests/test_user_characters.py
# 대표 캐릭터 저장소 저장/로드/삭제 (파일 I/O만, 네트워크 없음)

from __future__ import annotations

import json
import os
import tempfile
import unittest

from user_characters import UserCharacterStore


class UserCharacterStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmpdir.name, "user_characters.json")
        self.store = UserCharacterStore(path=self.path)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_set_get_delete(self) -> None:
        self.assertIsNone(self.store.get(42))
        self.store.set(42, " 테스트캐릭 ")
        self.assertEqual(self.store.get(42), "테스트캐릭")
        self.assertTrue(self.store.delete(42))
        self.assertIsNone(self.store.get(42))
        self.assertFalse(self.store.delete(42))

    def test_persists_across_instances(self) -> None:
        self.store.set(7, "모코코")
        again = UserCharacterStore(path=self.path)
        self.assertEqual(again.get(7), "모코코")

    def test_atomic_file_shape(self) -> None:
        self.store.set(1, "알파")
        self.store.set(2, "베타")
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw, {"1": "알파", "2": "베타"})
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_cannot_see_other_users_by_api(self) -> None:
        self.store.set(100, "내캐릭")
        self.assertIsNone(self.store.get(999))
        self.assertEqual(self.store.get(100), "내캐릭")

    def test_empty_name_ignored(self) -> None:
        self.store.set(3, "   ")
        self.assertIsNone(self.store.get(3))

    def test_corrupt_file_starts_empty(self) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not-json")
        store = UserCharacterStore(path=self.path)
        self.assertIsNone(store.get(1))
        # 원본 손상 파일은 그대로 두고, 새 저장 시에만 덮어씀
        store.set(1, "복구")
        self.assertEqual(UserCharacterStore(path=self.path).get(1), "복구")


if __name__ == "__main__":
    unittest.main()
