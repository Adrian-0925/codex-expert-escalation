"""Tests for the quota-optimisation layer: unittest adapter, run wrapper, issue tracking, observation."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay import issues, observe, run_cli, runs, tools, unittest_adapter, usage_hook  # noqa: E402

PY = sys.executable


def git(ws, *a):
    subprocess.run(["git", "-C", str(ws), *a], check=True, capture_output=True)


# Fixture suite: one pass, one skip, one failure with a subtest, one error, one warning.
SUITE = textwrap.dedent('''
    import unittest, warnings

    class T(unittest.TestCase):
        def test_ok(self):
            self.assertEqual(1, 1)

        @unittest.skip("not on this platform")
        def test_skip(self):
            pass

        def test_fail(self):
            for n in (1, 2):
                with self.subTest(n=n):
                    self.assertEqual(n, 1, "n should be one")

        def test_error(self):
            warnings.warn("old api", DeprecationWarning)
            raise KeyError("missing")
''')


class AdapterTests(unittest.TestCase):
    def run_suite(self, src, *args):
        d = tempfile.mkdtemp(prefix="adapter-")
        self.addCleanup(shutil.rmtree, d, True)
        Path(d, "test_x.py").write_text(src, encoding="utf-8")
        p = subprocess.run([PY, "-W", "always", "-m", "unittest", *args], cwd=d, capture_output=True, text=True)
        return p.stdout + p.stderr, p.returncode

    def test_detect(self):
        self.assertTrue(unittest_adapter.detect(["python", "-m", "unittest", "-v"]))
        self.assertTrue(unittest_adapter.detect([PY, "-X", "utf8", "-m", "unittest"]))
        self.assertFalse(unittest_adapter.detect(["python", "-m", "pytest"]))
        self.assertFalse(unittest_adapter.detect(["python", "script.py", "-m", "unittest"]))

    def test_verbose_failures_errors_skips_and_warnings_are_all_kept(self):
        text, code = self.run_suite(SUITE, "-v")
        r = unittest_adapter.parse(text, code)
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual((r["ran"], r["failures"], r["errors"], r["skipped"], r["passed"]), (4, 1, 1, 1, 1))
        kinds = sorted(b["kind"] for b in r["failures_detail"])
        self.assertEqual(kinds, ["ERROR", "FAIL"])
        fail = next(b for b in r["failures_detail"] if b["kind"] == "FAIL")
        self.assertIn("n should be one", fail["text"])
        self.assertIn("Traceback", fail["text"])
        self.assertEqual(fail["subtest"], "n=2")
        err = next(b for b in r["failures_detail"] if b["kind"] == "ERROR")
        self.assertEqual(err["exception"], "KeyError")
        self.assertEqual(r["skipped_detail"][0]["reason"], "not on this platform")
        self.assertTrue(any(w["category"] == "DeprecationWarning" for w in r["warnings"]))
        self.assertIn("test_x.T.test_ok", r["passed_test_ids"])

    def test_docstring_in_failure_header_is_kept(self):
        src = SUITE.replace("def test_fail(self):", 'def test_fail(self):\n        """Numbers above one fail."""')
        text, code = self.run_suite(src, "-v")
        r = unittest_adapter.parse(text, code)
        self.assertTrue(r["ok"], r.get("why"))
        fail = next(b for b in r["failures_detail"] if b["kind"] == "FAIL")
        self.assertIn("Numbers above one fail.", fail["text"])

    def test_quiet_run_is_parsed_without_names(self):
        text, code = self.run_suite(SUITE)
        r = unittest_adapter.parse(text, code)
        self.assertTrue(r["ok"], r.get("why"))
        self.assertFalse(r["verbose"])
        self.assertEqual(len(r["failures_detail"]), 2)

    def test_ok_and_no_tests(self):
        text, code = self.run_suite("import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n")
        self.assertEqual(unittest_adapter.parse(text, code)["status"], "passed")
        text, code = self.run_suite("x = 1\n")
        r = unittest_adapter.parse(text, code)
        self.assertTrue(r["ok"])
        self.assertEqual(r["status"], "no_tests")

    def test_untrustworthy_output_is_refused(self):
        self.assertFalse(unittest_adapter.parse("hello\nworld\n", 0)["ok"])
        mismatch = ("F\n" + "=" * 70 + "\nFAIL: t (m.T.t)\n" + "-" * 70 + "\nAssertionError: x\n\n"
                    + "-" * 70 + "\nRan 1 test in 0.001s\n\nFAILED (failures=2)\n")
        r = unittest_adapter.parse(mismatch, 1)
        self.assertFalse(r["ok"])
        self.assertIn("summary says", r["why"])
        two = "Ran 1 test in 0.1s\n\nOK\nRan 1 test in 0.1s\n\nOK\n"
        self.assertFalse(unittest_adapter.parse(two, 0)["ok"])

    def test_exit_code_wins_over_ok(self):
        r = unittest_adapter.parse("-" * 70 + "\nRan 1 test in 0.0s\n\nOK\n", 3)
        self.assertEqual(r["status"], "failed_exit_code")


class WorkspaceBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quota-")
        self.ws = Path(self.tmp, "ws")
        self.ws.mkdir()
        git(self.ws, "init", "-q")
        git(self.ws, "config", "user.email", "t@example.invalid")
        git(self.ws, "config", "user.name", "t")
        self.write("calc.py", "def f(x):\n    return x\n")
        self.write("test_calc.py", "import unittest, calc\n\nclass T(unittest.TestCase):\n"
                   "    def test_f(self):\n        self.assertEqual(calc.f(1), 2)\n"
                   + "".join(f"    def test_ok_{i}(self):\n        pass\n" for i in range(60)))
        git(self.ws, "add", ".")
        git(self.ws, "commit", "-q", "-m", "init")
        self.env = dict(os.environ)
        os.environ["CODEX_HOME"] = str(Path(self.tmp, "codex-home"))
        os.environ["RELAY_CONFIG"] = str(Path(self.tmp, "none.toml"))
        # Fixtures rewrite calc.py within a second at the same size, which a cached .pyc would mask.
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, text):
        Path(self.ws, name).parent.mkdir(parents=True, exist_ok=True)
        Path(self.ws, name).write_text(text, encoding="utf-8")

    def wrap(self, *cmd, opts=()):
        buf = io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.ws)
        try:
            with redirect_stdout(buf):
                code = run_cli.main([*opts, "--", *cmd])
        finally:
            os.chdir(cwd)
        return code, buf.getvalue()


class RunWrapperTests(WorkspaceBase):
    def test_bytecode_does_not_change_the_code_version(self):
        # Running the tests writes __pycache__ unless PYTHONDONTWRITEBYTECODE is set (it is not on CI).
        before = runs.code_version(self.ws)["id"]
        self.write("__pycache__/calc.cpython-311.pyc", "bytecode")
        self.write("pkg/__pycache__/m.cpython-313.pyc", "bytecode")
        self.write("stray.pyc", "bytecode")
        self.assertEqual(runs.code_version(self.ws)["id"], before)
        self.write("calc.py", "def f(x):\n    return x + 1\n")
        self.assertNotEqual(runs.code_version(self.ws)["id"], before)

    def test_rerun_with_bytecode_written_is_still_unchanged_code(self):
        os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
        self.wrap(PY, "-m", "unittest", "-v")
        self.assertTrue((self.ws / "__pycache__").is_dir())
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("known I1 (no_code_change)", out)

    def test_structured_view_keeps_failure_and_raw_log(self):
        code, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertEqual(code, 1)
        self.assertIn("ran 61, passed 60, failures 1", out)
        self.assertIn("FAIL: test_f", out)
        self.assertIn("AssertionError: 1 != 2", out)
        self.assertNotIn("test_ok_5 (", out)  # passing tests are reduced to a count
        run_id = out.split("[orchestrator run ", 1)[1].split(" ", 1)[0]
        raw = (self.ws / ".relay" / "runs" / run_id / "raw.log").read_text(encoding="utf-8")
        self.assertIn("test_ok_5 (test_calc.T.test_ok_5) ... ok", raw)
        meta = json.loads((self.ws / ".relay" / "runs" / run_id / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["exit_code"], 1)
        self.assertLess(meta["shown_bytes"], meta["raw_bytes"])
        found = runs.search(self.ws, run_id, "test_ok_5 (")
        self.assertEqual(found["matches"], 1)
        self.assertIn("test_ok_5", found["text"])
        self.assertIn("ok", runs.expand(self.ws, run_id, 1, 5)["text"])

    def test_crlf_output_is_not_doubled(self):
        out = self.wrap(PY, "-c", "import sys; sys.stdout.buffer.write(b'a\\r\\nb\\r\\r\\nc\\n')")[1]
        self.assertNotIn("\r", out)
        self.assertIn("a\nb\nc", out)

    def test_prune_keeps_newest_recent_and_active_task_runs(self):
        for _ in range(4):
            self.wrap(PY, "-c", "print(1)")
        ids = [r["run_id"] for r in runs.list_runs(self.ws)]  # newest first
        old = time.time() - 30 * 86400
        for rid in ids:
            os.utime(self.ws / ".relay" / "runs" / rid, (old, old))
        meta_p = self.ws / ".relay" / "runs" / ids[3] / "meta.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        meta["task_id"] = "T-active"
        meta_p.write_text(json.dumps(meta), encoding="utf-8")
        deleted = runs.prune(self.ws, keep_runs=1, keep_days=14, protect_task="T-active")
        self.assertEqual(sorted(deleted), sorted(ids[1:3]))
        left = {r["run_id"] for r in runs.list_runs(self.ws)}
        self.assertEqual(left, {ids[0], ids[3]})

    def test_each_run_has_its_own_record(self):
        self.wrap(PY, "-m", "unittest")
        self.wrap(PY, "-m", "unittest")
        listed = runs.list_runs(self.ws)
        self.assertEqual(len(listed), 2)
        self.assertNotEqual(listed[0]["run_id"], listed[1]["run_id"])

    def test_unknown_command_is_passed_through_unchanged(self):
        code, out = self.wrap(PY, "-c", "import sys; print('hello raw'); sys.exit(3)")
        self.assertEqual(code, 3)
        self.assertIn("raw output passed through unchanged: no adapter", out)
        self.assertIn("hello raw", out)

    def test_missing_program_passes_through(self):
        code, out = self.wrap("definitely-not-a-program-xyz", "-m", "unittest")
        self.assertEqual(code, 1)
        self.assertIn("could not start", out)
        self.assertIn("passed through unchanged", out)

    def test_log_save_failure_passes_output_through(self):
        (self.ws / ".relay").mkdir(exist_ok=True)
        (self.ws / ".relay" / "runs").write_text("not a directory", encoding="utf-8")
        code, out = self.wrap(PY, "-m", "unittest")
        self.assertEqual(code, 1)
        self.assertIn("raw log NOT saved", out)
        self.assertIn("AssertionError", out)

    def test_reproduction_is_not_a_failed_verification(self):
        tools.orchestrator_start({"workspace": str(self.ws), "goal": "fix f", "acceptance_criteria": ["tests pass"],
                                  "plan": ["reproduce", "fix"]})
        code, out = self.wrap(PY, "-m", "unittest", "-v", opts=("--step", "reproduce", "--reproduce"))
        self.assertEqual(code, 1)
        self.assertIn("reproduction (not a failed verification", out)
        self.assertIn("issues: new I1", out)
        st = tools.orchestrator_status({"workspace": str(self.ws)})
        self.assertEqual(st["steps"]["reproduce"]["failed_verifications"], 0)

    def test_rerun_of_unchanged_code_is_not_a_failed_verification(self):
        tools.orchestrator_start({"workspace": str(self.ws), "goal": "fix f", "acceptance_criteria": ["tests pass"],
                                  "plan": ["fix"]})
        self.wrap(PY, "-m", "unittest", "-v", opts=("--step", "fix"))
        _, out = self.wrap(PY, "-m", "unittest", "-v", opts=("--step", "fix"))
        self.assertIn("as a note, not a failed verification: rerun of unchanged code", out)
        _, out = self.wrap(PY, "-m", "unittest", "-v", opts=("--step", "fix"))
        self.assertNotIn("action escalate", out)
        st = tools.orchestrator_status({"workspace": str(self.ws)})
        self.assertEqual(st["steps"]["fix"]["failed_verifications"], 1)

    def test_repeat_reports_consistent_and_flaky_failures(self):
        self.write("test_flaky.py", "import os, unittest\n\nclass F(unittest.TestCase):\n"
                   "    def test_sometimes(self):\n        p = 'n.txt'\n"
                   "        n = int(open(p).read()) if os.path.exists(p) else 0\n"
                   "        with open(p, 'w') as fh:\n            fh.write(str(n + 1))\n"
                   "        self.assertEqual(n % 2, 0)\n")
        tools.orchestrator_start({"workspace": str(self.ws), "goal": "fix f", "acceptance_criteria": ["tests pass"],
                                  "plan": ["check"]})
        code, out = self.wrap(PY, "-m", "unittest", "-v", opts=("--step", "check", "--repeat", "3"))
        self.assertEqual(code, 1)
        self.assertIn("issues: new I1", out)
        self.assertIn("repeat 2/3: run ", out)
        self.assertIn("repeat 3/3: run ", out)
        self.assertIn("failed in every one of 3 runs, so not flaky: FAIL: test_f", out)
        self.assertIn("flaky, failing in only some of 3 runs: FAIL: test_sometimes", out)
        self.assertIn("(1/3)", out)
        self.assertIn("as a note, not a failed verification: flakiness check: 3 runs", out)
        self.assertEqual(out.count("AssertionError: 1 != 2"), 1)  # full output shown once, not per run
        st = tools.orchestrator_status({"workspace": str(self.ws)})
        self.assertEqual(st["steps"]["check"]["failed_verifications"], 0)
        runs_dir = self.ws / ".relay" / "runs"
        self.assertEqual(len(list(runs_dir.iterdir())), 3)

    def test_repeat_bounds(self):
        code, _ = self.wrap(PY, "-m", "unittest", opts=("--repeat", "11"))
        self.assertEqual(code, 2)
        code, out = self.wrap(PY, "-c", "print('hi')", opts=("--repeat", "2"))
        self.assertEqual(code, 0)
        self.assertIn("repeat verdict", out)

    def test_records_verification_in_active_task(self):
        tools.orchestrator_start({"workspace": str(self.ws), "goal": "fix f", "acceptance_criteria": ["tests pass"],
                                  "plan": ["fix"]})
        code, out = self.wrap(PY, "-m", "unittest", "-v", opts=("--step", "fix"))
        self.assertIn("recorded: step 'fix' verification fail", out)
        st = tools.orchestrator_status({"workspace": str(self.ws)})
        self.assertEqual(st["steps"]["fix"]["failed_verifications"], 1)
        self.write("calc.py", "def f(x):\n    return x + 1\n")
        code, out = self.wrap(PY, "-m", "unittest", "-v", opts=("--step", "fix"))
        self.assertEqual(code, 0)
        self.assertIn("now passing I1", out)
        self.assertIn("verification pass", out)
        self.write("calc.py", "def f(x):\n    return x + 1  # edited after the run\n")
        fin = tools.orchestrator_finish({"workspace": str(self.ws), "outcome": "completed",
                                         "acceptance_results": [{"criterion": "tests pass", "passed": True}]})
        self.assertEqual(fin["verification"], "stale")
        self.assertIn("run the tests again", fin["warning"])
        report = Path(fin["report_path"]).read_text(encoding="utf-8")
        self.assertIn("Verification freshness: stale", report)


class LightModeTests(WorkspaceBase):
    def test_instructions_and_tool_description_carry_light_mode(self):
        from relay import mcp_server
        light = mcp_server.build_instructions(True)[:250]
        for needle in ("ON by default", "Light first, bug fixes too", "orchestrator_runs", "`orchestrator` skill",
                       "orchestrator_start", "pure questions", "workspace", "only as orchestrator_runs says"):
            self.assertIn(needle, light)
        self.assertNotIn("Light first", mcp_server.build_instructions(False))
        desc = next(t["description"] for t in mcp_server.tool_list() if t["name"] == "orchestrator_runs")
        self.assertIn(str(tools.RUN_WRAPPER), desc)
        self.assertIn("switch to orchestrator_start", desc)
        self.assertIn("never light, however small", desc)
        self.assertIn("for bug fixes, even before the cause is known", desc)
        self.assertIn("--repeat N", desc)
        self.assertIn("parsing", mcp_server.build_instructions(True))

    def test_repeated_failure_without_a_task_points_to_full_mode(self):
        self.wrap(PY, "-m", "unittest", "-v")
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertNotIn("Call orchestrator_start", out)
        self.write("calc.py", "def f(x):\n    return x  # tweak\n")
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertNotIn("Call orchestrator_start", out)  # one failed fix is not stuck yet
        self.write("calc.py", "def f(x):\n    return x  # another tweak\n")
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("no orchestrator task is active (light mode). Call orchestrator_start", out)

    def test_light_mode_can_be_turned_off(self):
        from relay import config
        Path(os.environ["RELAY_CONFIG"]).write_text("[workflow]\nlight_small_tasks = false\n", encoding="utf-8")
        self.assertFalse(config.load(None).workflow["light_small_tasks"])
        Path(os.environ["RELAY_CONFIG"]).unlink()
        self.assertTrue(config.load(None).workflow["light_small_tasks"])


class IssueTests(WorkspaceBase):
    def test_repeat_detection_and_no_automatic_success(self):
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("issues: new I1", out)
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("known I1 (no_code_change)", out)
        self.assertNotIn("advice:", out)
        # Rerunning unchanged code proves the failure is reproducible; it is no failed fix, so no stuck.
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("advice: I1: failed the same way on every run of unchanged code", out)
        self.assertIn("not a reason to escalate", out)
        self.assertNotIn("escalate with reason", out)
        self.assertEqual(issues.load(self.ws)["issues"]["I1"]["status"], "open")
        self.write("calc.py", "def f(x):\n    return x  # tweak\n")
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("I1 (same_failure)", out)
        self.assertNotIn("advice:", out)
        self.write("calc.py", "def f(x):\n    return x  # tweak again\n")
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("I1 (same_failure)", out)
        self.assertIn("advice: I1: the same failure has come back", out)
        self.assertIn("escalate with reason repeated_failure", out)
        self.assertEqual(issues.load(self.ws)["issues"]["I1"]["status"], "stuck")
        self.write("calc.py", "def f(x):\n    return x * 3\n")
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("I1 (new_evidence)", out)
        self.assertEqual(issues.load(self.ws)["issues"]["I1"]["status"], "open")
        with self.assertRaises(ValueError):
            issues.update(self.ws, "I1", "fixed", "looks right", "x")
        self.write("calc.py", "def f(x):\n    return x + 1\n")
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("now passing I1", out)
        self.write("calc.py", "def f(x):\n    return 0\n")
        _, out = self.wrap(PY, "-m", "unittest", "-v")
        self.assertIn("I1 (regressed)", out)
        self.assertNotIn("new I", out)

    def test_strategy_change_is_not_a_blind_repeat(self):
        self.wrap(PY, "-m", "unittest", "-v")
        self.write("calc.py", "def f(x):\n    return x  # a\n")
        _, out = self.wrap(PY, "-m", "unittest", "-v", opts=("--strategy", "check the caller instead"))
        self.assertIn("I1 (same_failure_new_strategy)", out)
        self.assertNotIn("advice:", out)

    def test_quiet_run_does_not_confirm_a_pass(self):
        self.wrap(PY, "-m", "unittest", "-v")
        self.write("test_calc.py", "import unittest\nclass T(unittest.TestCase):\n    def test_g(self): pass\n")
        _, out = self.wrap(PY, "-m", "unittest")
        self.assertIn("a pass is not confirmed", out)
        self.assertEqual(issues.load(self.ws)["issues"]["I1"]["status"], "open")
        _, out = self.wrap(PY, "-m", "unittest")
        self.assertNotIn("a pass is not confirmed", out)  # said once, not on every run
        _, out = self.wrap(PY, "-c", "print('Ran 1 test in 0.0s')")
        self.assertNotIn("I1", out)  # other commands never mention it

    def test_review_findings_are_not_reported_twice(self):
        a = tools.orchestrator_issue({"workspace": str(self.ws), "action": "report",
                                      "title": "f ignores negative input", "evidence": "f(-1) returns -1"})
        b = tools.orchestrator_issue({"workspace": str(self.ws), "action": "report",
                                      "title": "F ignores negative input ", "evidence": "seen again"})
        self.assertFalse(a["already_reported"])
        self.assertTrue(b["already_reported"])
        self.assertEqual(a["issue"], b["issue"])
        with self.assertRaises(tools.ToolError):
            tools.orchestrator_issue({"workspace": str(self.ws), "action": "update", "issue_id": a["issue"],
                                      "status": "fixed", "evidence": ""})
        r = tools.orchestrator_issue({"workspace": str(self.ws), "action": "update", "issue_id": a["issue"],
                                      "status": "fixed", "evidence": "added abs() and a test"})
        self.assertEqual(r["status"], "fixed")


def _rollout(home: Path, thread_id: str, parent: str | None = None, source="vscode") -> Path:
    d = home / "sessions" / "2026" / "12" / "08"
    d.mkdir(parents=True, exist_ok=True)
    meta = {"id": thread_id, "cli_version": "0.174.0-alpha.17", "originator": "Codex Desktop",
            "thread_source": source, "creator_user_id": "user-SECRET", "creator_account_id": "acct-SECRET"}
    if parent:
        meta["parent_thread_id"] = parent
    ev = [
        {"timestamp": "2026-12-08T10:00:00Z", "type": "session_meta", "payload": meta},
        {"timestamp": "2026-12-08T10:00:01Z", "type": "event_msg", "payload": {
            "type": "thread_settings_applied", "thread_settings": {
                "model": "gpt-6.2-sol", "reasoning_effort": "medium", "service_tier": "default"}}},
        {"timestamp": "2026-12-08T10:00:02Z", "type": "token_usage_record", "payload": {
            "model": "gpt-6.2-sol", "usage": {"input_tokens": 1000, "cached_input_tokens": 400,
                                             "output_tokens": 50, "reasoning_output_tokens": 10}}},
        {"timestamp": "2026-12-08T10:00:02Z", "type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
            "primary": {"used_percent": 40.0, "window_minutes": 300}, "secondary": {"used_percent": 10.0},
            "plan_type": "plus"}}},
    ]
    for i in range(2):
        ev.append({"timestamp": f"2026-12-08T10:00:0{3 + i}Z", "type": "event_msg", "payload": {
            "type": "item_completed", "item": {
                "type": "CommandExecution", "command": ["pwsh", "-Command", "Get-Content a.py"],
                "parsed_cmd": [{"type": "read", "path": "a.py"}], "aggregated_output": "x" * 800,
                "exit_code": 0}}})
    ev += [
        {"timestamp": "2026-12-08T10:00:06Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": "McpToolCall", "server": "orchestrator", "tool": "orchestrator_status", "status": "completed",
            "result": {"content": [{"type": "text", "text": "{}"}]}}}},
        {"timestamp": "2026-12-08T10:00:07Z", "type": "token_usage_record", "payload": {
            "model": "gpt-6.2-sol", "usage": {"input_tokens": 2000, "cached_input_tokens": 1500, "output_tokens": 70}}},
        {"timestamp": "2026-12-08T10:00:07Z", "type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
            "primary": {"used_percent": 42.0, "window_minutes": 300}, "secondary": {"used_percent": 10.0}}}},
        {"timestamp": "2026-12-08T10:00:08Z", "type": "event_msg", "payload": {
            "type": "task_complete", "duration_ms": 8000}},
    ]
    f = d / f"rollout-2026-12-08T10-00-00-{thread_id}.jsonl"
    f.write_text("".join(json.dumps(e) + "\n" for e in ev), encoding="utf-8")
    return f


class ObserveTests(WorkspaceBase):
    def test_observation_keeps_measures_apart_and_marks_unknowns(self):
        home = Path(os.environ["CODEX_HOME"])
        tid = "01aaaaaa-0000-7000-8000-000000000001"
        _rollout(home, tid)
        _rollout(home, "01aaaaaa-0000-7000-8000-000000000002", parent=tid, source="guardian_review")
        o = observe.observe(self.ws, tid)
        th = o["thread"]
        self.assertEqual(th["settings_seen"][0]["service_tier"], "default")
        self.assertEqual(th["requests"]["total"], 2)
        self.assertIn("unknown", th["requests"]["failed_or_retried"])
        self.assertEqual(th["actual_tokens"]["gpt-6.2-sol"]["input_tokens"], 3000)
        self.assertEqual(th["tool_output"]["bytes"], 1600 + len(json.dumps({"content": [{"type": "text",
                                                                                            "text": "{}"}]})))
        self.assertEqual(th["tool_output"]["estimated_tokens"], th["tool_output"]["bytes"] // 4)
        self.assertEqual(th["account_quota"]["primary_delta_percent"], 2.0)
        self.assertEqual(th["repeats"]["same_file_read_again"], {"a.py": 2})
        self.assertEqual(th["turns"]["completed"], 1)
        self.assertEqual(o["subagents"][0]["source"], "guardian_review")
        self.assertNotIn("SECRET", json.dumps(o))

    def test_failed_requests_come_from_the_usage_hook_log(self):
        home = Path(os.environ["CODEX_HOME"])
        tid = "01dddddd-0000-7000-8000-000000000004"
        _rollout(home, tid)
        base = {"hook_event_name": "PostModelRequest", "cwd": str(self.ws), "session_id": tid, "model": "m"}
        self.assertIsNone(usage_hook.handle(base))  # no .relay folder: not a project using the plugin
        (self.ws / ".relay").mkdir()
        for status in ("ok", "ok", "error", "retry"):
            usage_hook.handle({**base, "status": status})
        usage_hook.handle({**base, "session_id": "other-thread", "status": "error"})
        lines = (self.ws / ".relay" / "usage-hook.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertIsNone(json.loads(lines[0])["task_id"])  # light mode: logged without a task
        fr = observe.observe(self.ws, tid)["thread"]["requests"]["failed_or_retried"]
        self.assertEqual((fr["requests_logged"], fr["not_ok"]), (4, 2))
        self.assertEqual(fr["by_status"], {"ok": 2, "error": 1, "retry": 1})
        # Entries before the observation window are left out.
        self.assertIsNone(usage_hook.request_status(self.ws, tid, time.time() + 3600))

    def test_usage_hook_log_rotates(self):
        (self.ws / ".relay").mkdir()
        log = self.ws / ".relay" / "usage-hook.jsonl"
        log.write_text("x" * (usage_hook.MAX_BYTES + 1), encoding="utf-8")
        usage_hook.handle({"cwd": str(self.ws), "session_id": "t", "status": "ok"})
        self.assertTrue((self.ws / ".relay" / "usage-hook.jsonl.1").is_file())
        self.assertEqual(len(log.read_text(encoding="utf-8").splitlines()), 1)

    def test_no_log_is_unknown(self):
        o = observe.observe(self.ws, "01bbbbbb-0000-7000-8000-000000000009")
        self.assertIn("unknown", o["thread"])
        self.assertIn("unknown", observe.observe(self.ws, None)["thread"])

    def test_time_window(self):
        home = Path(os.environ["CODEX_HOME"])
        tid = "01cccccc-0000-7000-8000-000000000003"
        f = _rollout(home, tid)
        s = observe.summarise_rollout(f, since="2026-12-08T10:00:05+00:00")
        self.assertEqual(s["requests"]["total"], 1)
        self.assertEqual(s["tool_output"]["by_tool"].get("shell"), None)



class AuditTests(WorkspaceBase):
    def test_audit_flags_size_duplicates_conflicts_and_stale_refs(self):
        from relay import audit
        home = Path(os.environ["CODEX_HOME"])
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.toml").write_text('service_tier = "default"\nproject_doc_max_bytes = 400\n',
                                          encoding="utf-8")
        (home / "AGENTS.md").write_text("- Always reply in Chinese to the user in every message.\n"
                                        "- Run the full test suite before you finish any task.\n", encoding="utf-8")
        self.write("AGENTS.md", "- Never reply in Chinese to the user in every message.\n"
                                "- Run the full test suite before you finish any task.\n"
                                "- Call relay_escalate when stuck; notes are in `docs/missing-file.md`.\n"
                                + "padding line for size\n" * 30)
        r = audit.audit(self.ws, home)
        proj = next(f for f in r["instructions"] if f["scope"] == "project")
        self.assertTrue(proj["over_limit"])
        self.assertTrue(any("run the full test suite" in d["text"] for d in r["duplicates"]))
        self.assertTrue(any("Chinese" in c["a"] and "Chinese" in c["b"] for c in r["possible_conflicts"]))
        refs = {x["ref"] for x in r["stale_references"]}
        self.assertIn("relay_escalate", refs)
        self.assertIn("docs/missing-file.md", refs)
        self.assertEqual(r["speed_tier"]["configured"], "default")
        self.assertEqual(r["own_injection"]["changed_since_last_audit"], "first audit")
        self.assertEqual(audit.audit(self.ws, home)["own_injection"]["changed_since_last_audit"], False)
        self.assertIn("unknown", r["measured_injection"])


class MemoryAuditTests(WorkspaceBase):
    def test_memory_files_and_reads_are_reported(self):
        from relay import audit
        home = Path(os.environ["CODEX_HOME"])
        (home / "memories" / "rollout_summaries").mkdir(parents=True)
        (home / "memories" / "MEMORY.md").write_text("m" * 20000, encoding="utf-8")
        (home / "memories" / "rollout_summaries" / "a.md").write_text("s" * 300, encoding="utf-8")
        (home / "config.toml").write_text("[features]\nmemories = true\n", encoding="utf-8")
        f = _rollout(home, "01dddddd-0000-7000-8000-000000000004")
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"timestamp": "2026-12-08T10:00:09Z", "type": "event_msg", "payload": {
                "type": "item_completed", "item": {"type": "CommandExecution", "exit_code": 0,
                                                   "command": ["pwsh", "-Command", r"Get-Content C:\u\.codex\memories\MEMORY.md"],
                                                   "aggregated_output": "x" * 9000}}}) + "\n")
        m = audit.codex_memories(home)
        self.assertEqual(m["files_bytes"]["MEMORY.md"], 20000)
        self.assertEqual(m["rollout_summaries"], {"count": 1, "bytes": 300})
        self.assertTrue(m["enabled"]["features.memories"])
        self.assertEqual(m["threads_reading_memories"], 1)
        self.assertEqual(m["avg_bytes_read_per_reading_thread"], 9000)


class IndexTests(WorkspaceBase):
    def test_lookup_returns_line_ranges_and_follows_file_changes(self):
        from relay import kindex
        self.write("README.md", "# Proj\n\n## Install\nstep 1\nstep 2\n\n## Usage\nrun it\n")
        r = kindex.lookup(self.ws, "install")
        self.assertEqual(r["hits"][0]["lines"], "3-6")
        self.assertIn("README.md", r["refreshed"]["added"])
        self.assertEqual(kindex.lookup(self.ws, "install")["refreshed"], {})
        self.write("README.md", "# Proj\n\n## Usage\nrun it\n\n## Install\nstep 1\n")
        r = kindex.lookup(self.ws, "install")
        self.assertEqual(r["refreshed"]["updated"], ["README.md"])
        self.assertEqual(r["hits"][0]["lines"], "6-7")
        Path(self.ws, "README.md").unlink()
        r = kindex.lookup(self.ws, "install")
        self.assertEqual(r["refreshed"]["removed"], ["README.md"])
        self.assertEqual(r["hits"], [])

    def test_code_fences_are_not_headings(self):
        from relay import kindex
        self.write("NOTES.md", "# A\n```\n# not a heading\n```\n## B\n")
        self.assertEqual(len(kindex.outline(self.ws, 3)["files"]["NOTES.md"]), 2)


if __name__ == "__main__":
    unittest.main()
