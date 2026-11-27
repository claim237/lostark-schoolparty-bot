from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ranking import format_ranking, tally
from store import PartyRequest


def _request(
    request_id: str,
    requester_id: int,
    name: str,
    status: str,
    participant_ids: list[int],
) -> PartyRequest:
    return PartyRequest(
        id=request_id,
        requester_id=requester_id,
        requester_name=name,
        raid="발탄",
        difficulty="노말",
        candidate_slots=["2026-11-27 21:00"],
        status=status,
        participant_ids=participant_ids,
        completed_at="2026-11-27T21:30:00+09:00" if status == "완료" else None,
    )


class TallyTests(unittest.TestCase):
    def test_counts_each_person_once_per_completed_party(self) -> None:
        requests = [
            _request("a", 10, "알파", "완료", [10, 20]),
            _request("b", 20, "브라보", "완료", [30]),
            _request("c", 10, "알파", "모집중", [40]),
        ]

        counts, names, parties = tally(requests)

        self.assertEqual(parties, 2)
        self.assertEqual(counts, {10: 1, 20: 2, 30: 1})
        self.assertEqual(names[10], "알파")
        self.assertEqual(names[20], "브라보")
        self.assertNotIn(40, counts)

    def test_format_lists_highest_count_first(self) -> None:
        text = format_ranking(
            {10: 2, 20: 2, 30: 1},
            {10: "나다", 20: "가나", 30: "다라"},
            4,
            "2026-11-05",
        )

        self.assertEqual(
            text,
            "\n".join(
                [
                    "🏆 완료 파티 누적 순위 (11/5 기준)",
                    "완료 버튼을 누른 파티만 집계해요. 완료된 파티 4개.",
                    "",
                    "🥇 가나 — 2회",
                    "🥈 나다 — 2회",
                    "🥉 다라 — 1회",
                ]
            ),
        )

    def test_format_says_when_nothing_is_complete(self) -> None:
        text = format_ranking({}, {}, 0, "2026-11-26")
        self.assertIn("아직 완료된 파티가 없어요.", text)
        self.assertIn("11/26", text)


class StorePinTests(unittest.TestCase):
    def test_loading_store_keeps_completion_records(self) -> None:
        records = [
            _request("open-1", 1, "모집", "모집중", []).to_dict(),
            _request("done-1", 2, "완료자", "완료", [3]).to_dict(),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "requests.json"
            path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
            state = Path(tmp) / "ranking_state.json"
            state.write_text('{"slot": "2026-11-19"}\n', encoding="utf-8")
            before = state.read_bytes()

            script = textwrap.dedent(
                """
                import json
                import os
                from store import store
                from ranking import tally

                loaded = {req.id: req for req in store.all_requests()}
                assert set(loaded) == {"open-1", "done-1"}
                assert loaded["done-1"].status == "완료"
                assert loaded["done-1"].participant_ids == [3]
                assert loaded["done-1"].completed_at == "2026-11-27T21:30:00+09:00"
                counts, names, parties = tally(store.all_requests())
                assert parties == 1
                assert counts[2] == 1 and counts[3] == 1
                assert names[2] == "완료자"
                on_disk = json.loads(open(os.environ["DATA_FILE"], encoding="utf-8").read())
                assert {item["id"] for item in on_disk} == {"open-1", "done-1"}
                """
            )
            env = os.environ.copy()
            env["DATA_FILE"] = str(path)
            env["PYTHONPATH"] = str(ROOT)
            completed = subprocess.run(
                [sys.executable, "-c", script],
                cwd=tmp,
                env=env,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                completed.returncode,
                0,
                completed.stdout + completed.stderr,
            )
            self.assertEqual(state.read_bytes(), before)
            self.assertEqual(
                {item["id"] for item in json.loads(path.read_text(encoding="utf-8"))},
                {"open-1", "done-1"},
            )


class StartupTests(unittest.TestCase):
    def test_import_ignores_leftover_ranking_state_and_keeps_show_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "requests.json"
            data.write_text("[]", encoding="utf-8")
            state = Path(tmp) / "ranking_state.json"
            state.write_text('{"slot": "2026-11-19"}\n', encoding="utf-8")
            before = state.read_bytes()
            script = textwrap.dedent(
                """
                import os
                from pathlib import Path
                import bot
                import config
                import ranking

                state = Path(os.environ["STATE_FILE"])
                assert state.read_bytes() == os.environ["STATE_BEFORE"].encode()
                assert not hasattr(config, "RANKING_CHANNEL_ID")
                assert not hasattr(ranking, "post_if_due")
                assert not hasattr(ranking, "post_now")
                assert not hasattr(bot, "weekly_ranking")
                names = {command.name for command in bot.bot.tree.get_commands()}
                assert "순위" in names
                assert "순위게시" not in names
                assert {"레이드패널", "학원팟패널", "신입전환"} <= names
                assert bot.newbie_promotion.is_running() is False
                """
            )
            env = os.environ.copy()
            env["DATA_FILE"] = str(data)
            env["STATE_FILE"] = str(state)
            env["STATE_BEFORE"] = before.decode()
            env["RANKING_CHANNEL_ID"] = "1554386122107392071"
            env["PYTHONPATH"] = str(ROOT)
            env.pop("DISCORD_TOKEN", None)
            completed = subprocess.run(
                [sys.executable, "-c", script],
                cwd=tmp,
                env=env,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertEqual(state.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
