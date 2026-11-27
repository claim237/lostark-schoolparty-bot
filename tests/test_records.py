# 모집·완료 기록과 남은 슬래시 명령. 순위 기능이 없어진 뒤에도 이 동작은 유지됩니다.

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

def _record(request_id: str, status: str) -> dict:
    completed = status == "완료"
    return {
        "id": request_id,
        "requester_id": 2 if completed else 1,
        "requester_name": "완료자" if completed else "모집",
        "raid": "발탄",
        "difficulty": "노말",
        "candidate_slots": ["2026-11-27 21:00"],
        "note": "",
        "status": status,
        "skill_level": "",
        "category": "레이드",
        "requester_role": "딜러",
        "requester_class": "버서커",
        "participant_ids": [3] if completed else [],
        "participant_roles": {},
        "participant_classes": {},
        "channel_id": None,
        "message_id": None,
        "guild_id": None,
        "created_at": "2026-11-27T12:00:00",
        "decided_by_id": 2 if completed else None,
        "completed_at": "2026-11-27T21:30:00+09:00" if completed else None,
        "decided_slot": None,
    }


def _run(script: str, env: dict[str, str], cwd: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


class StorePinTests(unittest.TestCase):
    def test_completion_records_stay_and_leftover_ranking_state_is_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "requests.json"
            path.write_text(
                json.dumps([_record("open-1", "모집중"), _record("done-1", "완료")], ensure_ascii=False),
                encoding="utf-8",
            )
            state = Path(tmp) / "ranking_state.json"
            state.write_text('{"slot": "2026-11-19"}\n', encoding="utf-8")
            before = state.read_bytes()
            script = textwrap.dedent(
                """
                import json
                import os
                from pathlib import Path
                from store import PartyRequest, store

                done = store.get("done-1")
                assert done is not None
                assert done.status == "완료"
                assert done.participant_ids == [3]
                assert done.completed_at == "2026-11-27T21:30:00+09:00"
                assert [req.id for req in store.open_requests()] == ["open-1"]

                store.remove("open-1")
                assert store.get("open-1") is None
                assert store.get("done-1").status == "완료"

                fresh = PartyRequest(
                    id="open-2",
                    requester_id=4,
                    requester_name="새요청",
                    raid="발탄",
                    difficulty="노말",
                    candidate_slots=["2026-11-27 22:00"],
                )
                store.add(fresh)
                fresh.status = "완료"
                fresh.decided_by_id = 4
                fresh.completed_at = "2026-11-27T22:00:00+09:00"
                store.update(fresh)

                on_disk = json.loads(Path(os.environ["DATA_FILE"]).read_text(encoding="utf-8"))
                by_id = {item["id"]: item for item in on_disk}
                assert set(by_id) == {"done-1", "open-2"}
                assert by_id["done-1"]["status"] == "완료"
                assert by_id["done-1"]["participant_ids"] == [3]
                assert by_id["open-2"]["status"] == "완료"
                assert by_id["open-2"]["completed_at"] == "2026-11-27T22:00:00+09:00"
                """
            )
            env = os.environ.copy()
            env["DATA_FILE"] = str(path)
            env["PYTHONPATH"] = str(ROOT)
            completed = _run(script, env, tmp)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertEqual(state.read_bytes(), before)


class CommandSyncTests(unittest.TestCase):
    def test_startup_ignores_ranking_state_and_sync_drops_ranking_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "requests.json"
            data.write_text("[]", encoding="utf-8")
            state = Path(tmp) / "ranking_state.json"
            state.write_text('{"slot": "2026-11-19"}\n', encoding="utf-8")
            before = state.read_bytes()
            script = textwrap.dedent(
                """
                import asyncio
                import importlib
                import inspect
                import os
                from pathlib import Path

                import bot
                import config

                state = Path(os.environ["STATE_FILE"])
                assert state.read_bytes() == os.environ["STATE_BEFORE"].encode()
                assert not hasattr(config, "RANKING_CHANNEL_ID")
                assert not hasattr(bot, "weekly_ranking")
                try:
                    importlib.import_module("ranking")
                except ModuleNotFoundError:
                    pass
                else:
                    raise SystemExit("ranking module still imports")

                names = {command.name for command in bot.bot.tree.get_commands()}
                assert names == {"레이드패널", "학원팟패널", "신입전환"}
                assert bot.newbie_promotion.is_running() is False

                source = inspect.getsource(bot.on_ready)
                assert "await bot.tree.sync()" in source
                assert "weekly_ranking" not in source

                captured = {}

                async def fake_global(application_id, payload):
                    captured["application_id"] = application_id
                    captured["names"] = [item["name"] for item in payload]
                    return [
                        {
                            "id": str(index),
                            "application_id": str(application_id),
                            "name": item["name"],
                            "description": item.get("description") or "",
                            "type": item.get("type", 1),
                        }
                        for index, item in enumerate(payload, start=1)
                    ]

                async def fake_guild(*args, **kwargs):
                    raise AssertionError("guild sync does not replace global commands")

                bot.bot._connection.application_id = 999
                bot.bot.http.bulk_upsert_global_commands = fake_global
                bot.bot.http.bulk_upsert_guild_commands = fake_guild
                synced = asyncio.run(bot.bot.tree.sync())
                assert captured["application_id"] == 999
                assert set(captured["names"]) == {"레이드패널", "학원팟패널", "신입전환"}
                assert [command.name for command in synced] == captured["names"]
                """
            )
            env = os.environ.copy()
            env["DATA_FILE"] = str(data)
            env["STATE_FILE"] = str(state)
            env["STATE_BEFORE"] = before.decode()
            env["RANKING_CHANNEL_ID"] = "1554386122107392071"
            env["PYTHONPATH"] = str(ROOT)
            env.pop("DISCORD_TOKEN", None)
            completed = _run(script, env, tmp)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertEqual(state.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
