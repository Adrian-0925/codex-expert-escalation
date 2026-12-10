"""Offline checks for scripts/bench_exec.py (no codex calls)."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import bench_exec  # noqa: E402


def cmd(command, output="", code=0):
    return json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": command,
                                                         "aggregated_output": output, "exit_code": code}})


class ParseEventsTests(unittest.TestCase):
    def test_counts_tokens_and_test_runs(self):
        r = bench_exec.parse_events([
            cmd("python -m unittest -v", "x" * 100, 1),
            cmd("python -X utf8 'C:/p/orchestrator_run.py' -- python -m unittest -v", "y" * 10, 1),
            cmd("rg -n 'orchestrator_runs|pytest' MEMORY.md", "z" * 5),
            cmd("Get-Content a.py", "w" * 7),
            json.dumps({"type": "item.completed", "item": {"type": "mcp_tool_call", "tool": "orchestrator_start"}}),
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 60,
                                                             "output_tokens": 5}}),
            "not json",
        ])
        self.assertEqual(r["commands"], 4)
        self.assertEqual(r["command_output_bytes"], 122)
        self.assertEqual(r["test_runs"], 2)  # a search for the words is not a test run
        self.assertEqual(r["test_output_bytes"], 110)
        self.assertEqual(r["wrapper_runs"], 1)
        self.assertEqual(r["nonzero_exits"], 2)
        self.assertEqual(r["mcp_calls"], ["orchestrator_start"])
        self.assertEqual(r["uncached_input_tokens"], 40)

    def test_summary_table_has_both_conditions(self):
        base = bench_exec.parse_events([])
        rows = [dict(base, condition=c, all_tests_pass=True, seconds=s) for c, s in (("off", 3), ("on", 1), ("on", 2))]
        table = bench_exec.summary(rows)
        self.assertIn("plugin on: median (each run) | plugin off", table)
        self.assertIn("| all tests pass | 2/2 | 1/1 |", table)
        self.assertIn("| seconds | 2 (1, 2) | 3 (3) |", table)


if __name__ == "__main__":
    unittest.main()
