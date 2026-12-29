import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).parents[1] / "tools/measure_waits.py"
SPEC = importlib.util.spec_from_file_location("measure_waits", SCRIPT)
waits = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(waits)


class TimingTests(unittest.TestCase):
    def test_parallel_calls_model_work_and_fixed_start_scenario(self):
        stats = waits.summarize([
            ("sleep", 0, 100, False), ("sleep", 10, 30, False),
            ("mcpToolCall", 50, 120, True),
        ], [(10, 20), (100, 160)])
        self.assertEqual(stats["sumMs"], 190)
        self.assertEqual(stats["unionMs"], 120)
        self.assertEqual(stats["withoutVisibleModelWorkMs"], 90)
        self.assertEqual(stats["explicitWaitMs"], 100)
        self.assertEqual(stats["families"]["mcpToolCall"]["reportedFailures"], 1)
        self.assertEqual(stats["families"]["mcpToolCall"]["exclusiveMs"], 0)
        self.assertEqual(stats["families"]["sleep"]["exclusiveMs"], 40)
        self.assertEqual(stats["families"]["sleep"]["modeledReductionAt10xMs"], 30)

    def test_local_aggregate_filters_sources_turns_and_duplicate_calls(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder) / "has # and ?"
            home.mkdir()
            state = sqlite3.connect(home / "state_5.sqlite")
            state.execute("CREATE TABLE threads(id, cwd, originator, rollout_path, updated_at, archived)")
            state.executemany("INSERT INTO threads VALUES (?,?,?,?,300,0)", [
                ("a", "/private", "codex-tui", "/logs"),
                ("b", "/second", "Codex Desktop", "/logs"),
                ("c", "/other", "unknown", "/logs"),
                ("d", "/.t3/other", "codex-tui", "/logs"),
            ])
            state.commit()
            state.close()
            db = sqlite3.connect(home / "thread_history_1.sqlite")
            db.execute("CREATE TABLE thread_turns(thread_id, turn_id, started_at, completed_at, status)")
            db.execute("CREATE TABLE thread_items(thread_id, turn_id, item_id, item_type, "
                       "started_at_ms, completed_at_ms, item_json)")
            for thread in "abcd":
                db.execute("INSERT INTO thread_turns VALUES (?, 'turn', 100, 110, 'completed')", (thread,))
                db.execute("INSERT INTO thread_items VALUES (?, 'turn', 'shared', 'collabAgentToolCall', "
                           "100000, 104000, ?)", (thread, json.dumps({"tool": "wait", "prompt": "private"})))
            db.execute("INSERT INTO thread_turns VALUES ('a','open',120,NULL,'inProgress')")
            db.executemany("INSERT INTO thread_items VALUES (?,?,?,?,?,?,?)", [
                ("a", "turn", "1", "commandExecution", 103000, 105000, '{"status":"failed","command":"private"}'),
                ("a", "turn", "2", "commandExecution", 105000, 106000, '{"command":"private"}'),
                ("a", "turn", "3", "sleep", 106000, None, '{}'),
                ("a", "turn", "4", "sleep", 108000, 106000, '{}'),
                ("a", "turn", "5", "commandExecution", 100000, 190000, '{}'),
                ("a", "turn", "6", "userMessage", 100000, 108000, 'private'),
                ("a", "open", "7", "webSearch", 121000, 125000, '{}'),
                ("b", "turn", "8", "reasoning", 101000, 103000, '{}'),
                ("b", "turn", "9", "sleep", 110000, 110900, '{}'),
                ("c", "turn", "10", "mcpToolCall", 104000, 108000, 'private'),
                ("d", "turn", "11", "sleep", 104000, 108000, '{}'),
            ])
            db.commit()
            db.close()
            before = {p.name: p.read_bytes() for p in home.iterdir()}
            result = waits.measure(home, 100, 200)
            self.assertEqual(result["calls"], 4)
            self.assertEqual(result["threads"], 2)
            self.assertEqual(result["projects"], 2)
            self.assertEqual(result["unionMs"], 6900)
            self.assertEqual(result["explicitWaitMs"], 4900)
            self.assertEqual(result["withoutVisibleModelWorkMs"], 4900)
            self.assertEqual(result["families"]["commandExecution"]["reportedFailures"], 1)
            self.assertEqual(result["skippedItems"], {"duplicate": 1, "invalid": 2, "outsideTurn": 1})
            self.assertNotIn("private", json.dumps(result))
            self.assertEqual(waits.measure(home, 100, 110)["calls"], 0)
            self.assertEqual(before, {p.name: p.read_bytes() for p in home.iterdir()})

    def test_missing_database_is_not_created_or_reported_as_zero_wait(self):
        with tempfile.TemporaryDirectory() as folder:
            run = subprocess.run(
                [sys.executable, str(SCRIPT), "--codex-home", folder,
                 "--since", "2026-01-01", "--until", "2026-01-02"],
                text=True, capture_output=True,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stdout, "")
            self.assertNotIn(folder, run.stderr)
            self.assertEqual(list(Path(folder).iterdir()), [])
