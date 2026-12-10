"""Offline tests: no model calls. The codex binary is replaced by tests/fake_codex.py."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay import strength, tools  # noqa: E402
from relay.state import Store  # noqa: E402

FAKE = str(ROOT / "tests" / "fake_codex.py")


def git(ws, *args):
    subprocess.run(["git", "-C", ws, *args], check=True, capture_output=True)


class RelayTestBase(unittest.TestCase):
    backend = "exec"
    extra_cfg = ""
    escalation_mode = ""  # empty = the default (eager)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="relay-test-")
        self.ws = os.path.join(self.tmp, "ws")
        os.makedirs(self.ws)
        git(self.ws, "init", "-q")
        git(self.ws, "config", "user.email", "t@example.invalid")
        git(self.ws, "config", "user.name", "t")
        Path(self.ws, "calc.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
        git(self.ws, "add", ".")
        git(self.ws, "commit", "-q", "-m", "init")
        self.argv_log = os.path.join(self.tmp, "argv.jsonl")
        cfg = Path(self.tmp, "relay.toml")
        cmd = json.dumps([sys.executable, FAKE])
        cfg.write_text(
            f"[expert]\nbackend = \"{self.backend}\"\ncodex_command = {cmd}\n"
            + (f"escalation_mode = \"{self.escalation_mode}\"\n" if self.escalation_mode else "")
            + f"[budget]\nexpert_timeout_sec = 5\nmax_escalations_per_task = 2\n" + self.extra_cfg,
            encoding="utf-8")
        self.env_backup = dict(os.environ)
        os.environ["RELAY_CONFIG"] = str(cfg)
        os.environ["FAKE_ARGV_LOG"] = self.argv_log
        os.environ["FAKE_EXPERT_EDIT"] = "calc.py::def f(x):\n    return x + 1\n"
        for k in ("FAKE_QUOTA", "FAKE_EXPERT_MODE", "RELAY_ROLE", "RELAY_CODEX_COMMAND", "FAKE_THREAD",
                  "CODEX_THREAD_ID"):
            os.environ.pop(k, None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env_backup)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, **kw):
        args = {"workspace": self.ws, "goal": "Make f increment", "acceptance_criteria": ["f(1) == 2"],
                "constraints": ["no new deps"], "plan": ["fix-f", "test"]}
        args.update(kw)
        return tools.orchestrator_start(args)

    def record_fail(self, step="fix-f"):
        return tools.orchestrator_record({"workspace": self.ws, "step": step, "kind": "verification", "outcome": "fail",
                                   "summary": "test failed", "command": "python -m unittest",
                                   "evidence": "AssertionError: 1 != 2"})

    def escalate(self, **kw):
        args = {"workspace": self.ws, "reason": "repeated_failure", "step": "fix-f",
                "question": "Why does f(1) return 1 and how should it be fixed?", "deliverable": "patch",
                "completed": ["read calc.py"], "failed_attempts": ["changed docstring"],
                "blockers": "test keeps failing", "relevant_files": ["calc.py"],
                "verification_commands": ["python -c \"import calc; assert calc.f(1)==2\""]}
        args.update(kw)
        return tools.orchestrator_escalate(args)


class BalancedModeTests(RelayTestBase):
    escalation_mode = "balanced"

    def test_second_failure_advises_escalation(self):
        out = self.start()
        self.assertEqual(out["escalation_mode"], "balanced")
        self.assertNotIn("eager", out["next"])
        self.assertEqual(self.record_fail()["action"], "continue")
        self.assertEqual(self.record_fail()["action"], "escalate")


class EagerModeTests(RelayTestBase):
    """Default mode: hard parts go to the expert up front, first real failure escalates."""

    def test_default_is_eager_and_start_says_to_escalate_hard_parts_first(self):
        out = self.start()
        self.assertEqual(out["escalation_mode"], "eager")
        self.assertIn("Escalation mode is eager", out["next"])
        self.assertIn("do not try it first", out["next"])
        self.assertIn("never the whole feature", out["next"])
        self.assertIn("You keep the easy parts", out["next"])
        self.assertIn("Escalations left for this task: 2", out["next"])
        state = tools.orchestrator_status({"workspace": self.ws})
        self.assertEqual(json.loads(Path(self.ws, ".relay", "tasks", state["task_id"], "state.json")
                                    .read_text(encoding="utf-8"))["escalation_mode"], "eager")

    def test_expert_is_told_to_do_only_the_hard_core(self):
        self.start()
        out = self.escalate(reason="hard_subproblem", notes="I will write the loop and the tests.")
        handoff = Path(out["handoff_path"]).read_text(encoding="utf-8")
        self.assertIn("do the hard core only", handoff)
        self.assertIn("not exhaustive searches", handoff)
        self.assertIn('orchestrator_run.py" -- <test command>', handoff)  # tests through the wrapper
        self.assertIn("Do not add\n   `--step`", handoff)
        self.assertIn("I will write the loop and the tests.", handoff)

    def test_first_failure_advises_escalation_except_obvious_slips(self):
        self.start()
        r = self.record_fail()
        self.assertEqual(r["action"], "escalate")
        self.assertIn("obvious slip", r["advice"])
        self.assertEqual(self.record_fail()["action"], "escalate")

    def test_no_escalation_advice_once_budget_is_used(self):
        self.start()
        self.escalate(); self.escalate()
        self.assertEqual(self.record_fail()["action"], "continue")
        self.assertEqual(self.record_fail()["action"], "stop_and_report")
        resumed = self.start()
        self.assertTrue(resumed["resumed"])
        self.assertNotIn("Escalation mode is eager", resumed["next"])

    def test_not_stronger_thread_gets_no_eager_prompt(self):
        meta = {"x-codex-turn-metadata": {"model": "gpt-6.2-astra", "reasoning_effort": "max"}}
        out = self.start(_thread_from_call=strength.thread_from_call({"_meta": meta}))
        self.assertEqual(out["expert_check"]["verdict"], "not_stronger")
        self.assertNotIn("Escalation mode is eager", out["next"])

    def test_resume_repeats_the_eager_prompt(self):
        self.start()
        resumed = self.start()
        self.assertTrue(resumed["resumed"])
        self.assertEqual(resumed["escalation_mode"], "eager")
        self.assertIn("Escalation mode is eager", resumed["next"])


class ExecBackendTests(RelayTestBase):

    def test_escalation_runs_expert_and_records_everything(self):
        self.start()
        self.record_fail(); self.record_fail()
        out = self.escalate()
        self.assertEqual(out["status"], "completed")
        self.assertEqual(out["expert_result"]["status"], "solved")
        self.assertEqual(out["files_changed_in_workspace"], ["calc.py"])
        self.assertEqual(out["usage"]["input_tokens"], 1000)
        self.assertEqual(out["action"], "continue_from_handback")
        self.assertIn("return x + 1", Path(self.ws, "calc.py").read_text(encoding="utf-8"))
        handoff = Path(out["handoff_path"]).read_text(encoding="utf-8")
        for section in ("## 1. User goal", "### Acceptance criteria", "## 2. Confirmed constraints",
                        "## 3. Plan and completed work", "## 4. Current code state", "## 5. Commands run",
                        "## 6. Failed attempts", "## 7. Current blocker", "## 8. What is needed"):
            self.assertIn(section, handoff)
        self.assertIn("AssertionError: 1 != 2", handoff)
        call = json.loads(Path(self.argv_log).read_text(encoding="utf-8").splitlines()[-1])
        argv = call["argv"]
        self.assertEqual(argv[argv.index("-m") + 1], "gpt-6.2-astra")
        self.assertIn('model_reasoning_effort="max"', argv)  # default expert effort since 0.4.0
        self.assertEqual(argv[argv.index("-s") + 1], "workspace-write")
        self.assertIn("mcp_servers.orchestrator.enabled=false", argv)
        self.assertIn("agents.enabled=false", argv)
        self.assertIn("--ephemeral", argv)
        self.assertEqual(call["role_env"], "expert")
        st = tools.orchestrator_status({"workspace": self.ws})
        self.assertEqual(st["steps"]["fix-f"]["failed_since_escalation"], 0)
        self.assertEqual(st["escalations_remaining"], 1)
        self.assertIsNone(st["in_flight"])

    def test_advice_deliverable_is_read_only(self):
        self.start()
        self.escalate(deliverable="decision", reason="design_decision")
        argv = json.loads(Path(self.argv_log).read_text(encoding="utf-8").splitlines()[-1])["argv"]
        self.assertEqual(argv[argv.index("-s") + 1], "read-only")

    def test_budget_stops_loops(self):
        self.start()
        self.assertEqual(self.escalate()["status"], "completed")
        self.assertEqual(self.escalate()["status"], "completed")
        out = self.escalate()
        self.assertEqual(out["status"], "refused")
        self.assertEqual(out["action"], "stop_and_report")
        self.record_fail(); r = self.record_fail()
        self.assertEqual(r["action"], "stop_and_report")

    def test_quota_reached_skips_without_spending_budget(self):
        os.environ["FAKE_QUOTA"] = "reached"
        self.start()
        out = self.escalate()
        self.assertEqual(out["status"], "skipped_quota")
        self.assertFalse(Path(self.argv_log).exists())
        self.assertEqual(tools.orchestrator_status({"workspace": self.ws})["escalations_remaining"], 2)

    def test_expert_cannot_escalate(self):
        self.start()
        os.environ["RELAY_ROLE"] = "expert"
        with self.assertRaises(tools.ToolError):
            self.escalate()

    def test_timeout_and_garbage_are_reported(self):
        self.start()
        os.environ["FAKE_EXPERT_MODE"] = "sleep"
        out = self.escalate()
        self.assertEqual(out["status"], "timed_out")
        self.assertEqual(out["action"], "inspect_then_decide")
        os.environ["FAKE_EXPERT_MODE"] = "garbage"
        out = self.escalate()
        self.assertEqual(out["status"], "failed")
        self.assertIn("could not produce JSON", out["raw_final_message"])

    def test_blocked_expert_stops(self):
        self.start()
        os.environ["FAKE_EXPERT_MODE"] = "blocked"
        self.assertEqual(self.escalate()["action"], "stop_and_report")

    def test_resume_and_interrupted_escalation(self):
        self.start()
        self.record_fail()
        store = Store(self.ws)
        state = store.load(store.active_task_id())
        state["escalations"].append({"id": "E1", "status": "running", "backend": "exec", "reason": "x",
                                     "counts_against_budget": True})
        state["in_flight"] = "E1"
        store.save(state)
        out = self.start(goal="something else")
        self.assertTrue(out["resumed"])
        self.assertEqual(out["goal"], "Make f increment")
        self.assertIn("interrupted", out["warning"])
        self.assertEqual(out["escalations"][0]["status"], "interrupted")
        self.assertIsNone(out["in_flight"])

    def test_finish_writes_report(self):
        self.start()
        self.escalate()
        out = tools.orchestrator_finish({"workspace": self.ws, "outcome": "completed", "summary": "done",
                                  "acceptance_results": [{"criterion": "f(1) == 2", "passed": True,
                                                          "evidence": "assert ok"}]})
        report = Path(out["report_path"]).read_text(encoding="utf-8")
        self.assertIn("Expert tokens: input 1000 (cached 400)", report)
        self.assertIn("start 42 -> finish 42", report)
        self.assertIsNone(Store(self.ws).active_task_id())
        self.assertTrue(Path(self.ws, ".relay", ".gitignore").exists())

    def test_force_new_supersedes(self):
        first = self.start()
        second = self.start(force_new=True, goal="new goal")
        self.assertFalse(second["resumed"])
        self.assertNotEqual(first["task_id"], second["task_id"])


class UsageHookTests(RelayTestBase):
    def run_hook(self, payload):
        return subprocess.run([sys.executable, str(ROOT / "orchestrator_usage_hook.py")], input=json.dumps(payload),
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_hook_logs_only_during_active_task_and_finish_aggregates(self):
        payload = {"hook_event_name": "PostModelRequest", "cwd": self.ws, "session_id": "s", "turn_id": "t",
                   "model": "gpt-6.2-sol", "status": "ok",
                   "token_usage": {"input_tokens": 500, "output_tokens": 70, "note": "x"}}
        r = self.run_hook(payload)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        log = Path(self.ws, ".relay", "usage-hook.jsonl")
        self.assertFalse(log.exists())  # no .relay folder yet (project not using the plugin) -> nothing logged
        self.start()
        self.run_hook(payload)
        self.run_hook({**payload, "model": "gpt-6.2-astra", "agent_type": "orchestrator_expert"})
        self.assertEqual(self.run_hook({"garbage": True}).returncode, 0)
        self.assertEqual(subprocess.run([sys.executable, str(ROOT / "orchestrator_usage_hook.py")], input="not json",
                                        capture_output=True, text=True).returncode, 0)
        out = tools.orchestrator_finish({"workspace": self.ws, "outcome": "partial", "acceptance_results": []})
        usage = out["hook_usage_by_model"]
        self.assertEqual(usage["gpt-6.2-sol (root)"], {"requests": 1, "input_tokens": 500, "output_tokens": 70})
        self.assertEqual(usage["gpt-6.2-astra (orchestrator_expert)"]["requests"], 1)
        self.assertIn("gpt-6.2-sol (root)", Path(out["report_path"]).read_text(encoding="utf-8"))

    def test_hooks_tool_add_remove_preserves_other_hooks(self):
        home = Path(self.tmp, "codexhome")
        home.mkdir()
        original = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other.cmd", "timeout": 5}]}]}}
        (home / "hooks.json").write_text(json.dumps(original), encoding="utf-8")
        env = {**os.environ, "CODEX_HOME": str(home)}
        tool = str(ROOT / "scripts" / "hooks_tool.py")
        subprocess.run([sys.executable, tool, "add"], env=env, check=True, capture_output=True)
        subprocess.run([sys.executable, tool, "add"], env=env, check=True, capture_output=True)
        data = json.loads((home / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["hooks"]["PostModelRequest"]), 1)
        self.assertEqual(data["hooks"]["Stop"], original["hooks"]["Stop"])
        subprocess.run([sys.executable, tool, "remove"], env=env, check=True, capture_output=True)
        self.assertEqual(json.loads((home / "hooks.json").read_text(encoding="utf-8")), original)
        self.assertTrue(list(home.glob("hooks.json.relay-backup-*")))

    def test_hooks_tool_manages_rewrite_hook_separately(self):
        home = Path(self.tmp, "codexhome2")
        home.mkdir()
        env = {**os.environ, "CODEX_HOME": str(home)}
        tool = str(ROOT / "scripts" / "hooks_tool.py")
        subprocess.run([sys.executable, tool, "add", "all"], env=env, check=True, capture_output=True)
        data = json.loads((home / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(data["hooks"]["PreToolUse"][0]["matcher"], "Bash")
        self.assertIn("orchestrator_rewrite_hook.py", data["hooks"]["PreToolUse"][0]["hooks"][0]["command"])
        self.assertEqual(len(data["hooks"]["PostModelRequest"]), 1)
        subprocess.run([sys.executable, tool, "remove", "rewrite"], env=env, check=True, capture_output=True)
        data = json.loads((home / "hooks.json").read_text(encoding="utf-8"))
        self.assertNotIn("PreToolUse", data["hooks"])
        self.assertEqual(len(data["hooks"]["PostModelRequest"]), 1)
        self.assertEqual(subprocess.run([sys.executable, tool, "add", "bogus"], env=env,
                                        capture_output=True).returncode, 2)


class RewriteHookTests(RelayTestBase):
    wrapper_prefix = 'python -X utf8 "' if sys.platform == "win32" else f"{shlex.quote(sys.executable)} -X utf8 "

    def run_hook(self, payload):
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        r = subprocess.run([sys.executable, str(ROOT / "orchestrator_rewrite_hook.py")], input=raw,
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def payload(self, command, tool="Bash", **extra):
        return {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.ws,
                "tool_input": {"command": command, **extra}}

    def test_plain_unittest_command_is_wrapped(self):
        out = self.run_hook(self.payload("python -m unittest -v tests.test_x", timeout_ms=5000))
        spec = out["hookSpecificOutput"]
        self.assertEqual((spec["hookEventName"], spec["permissionDecision"]), ("PreToolUse", "allow"))
        new = spec["updatedInput"]["command"]
        self.assertTrue(new.startswith(self.wrapper_prefix))
        self.assertIn("orchestrator_run.py", new)
        self.assertTrue(new.endswith(" -- python -m unittest -v tests.test_x"))
        self.assertEqual(spec["updatedInput"]["timeout_ms"], 5000)  # other input fields kept

    def test_setup_statements_are_kept_and_only_the_last_is_wrapped(self):
        script = ("$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()\r\n"
                  "$env:E2E_PORT='5183'; $env:Path = 'C:\\tools;' + $env:Path\r\n"
                  "  npx playwright test --project chromium\r\n")
        new = self.run_hook(self.payload(script))["hookSpecificOutput"]["updatedInput"]["command"]
        head = script[: script.index("  npx")]
        self.assertTrue(new.startswith(head + "  " + self.wrapper_prefix), new)
        self.assertTrue(new.endswith(" -- npx playwright test --project chromium\r\n"), new)
        self.assertIn("$env:E2E_PORT='5183'; $env:Path = 'C:\\tools;' + $env:Path\r\n", new)
        new = self.run_hook(self.payload("$env:X=1; python -m unittest"))["hookSpecificOutput"]["updatedInput"]["command"]
        self.assertTrue(new.startswith("$env:X=1; " + self.wrapper_prefix), new)
        # A final `exit $LASTEXITCODE` stays: the wrapper exits with the command's own code.
        new = self.run_hook(self.payload("$env:X=1\nnpx playwright test\nexit $LASTEXITCODE\n"))
        new = new["hookSpecificOutput"]["updatedInput"]["command"]
        self.assertTrue(new.startswith("$env:X=1\n" + self.wrapper_prefix), new)
        self.assertTrue(new.endswith(" -- npx playwright test\nexit $LASTEXITCODE\n"), new)
        self.assertIsNone(self.run_hook(self.payload("npx playwright test\nexit $code")))

    def test_playwright_script_is_wrapped_only_when_it_runs_playwright(self):
        Path(self.ws, "package.json").write_text(json.dumps(
            {"scripts": {"test:e2e": "playwright test", "build": "vite build"}}), encoding="utf-8")
        self.assertIsNotNone(self.run_hook(self.payload("npm run test:e2e")))
        self.assertIsNotNone(self.run_hook(self.payload("npx playwright test --project chromium")))
        self.assertIsNone(self.run_hook(self.payload("npm run build")))

    def test_left_alone(self):
        for cmd in ("git status", "python script.py", "python -m pip",
                    "python -m unittest; rm -rf x", "python -m unittest | Select-Object -Last 5",
                    "python -m unittest 2>&1", "cd tests && python -m unittest",
                    "python -m unittest\nwhoami", "$env:X = 'a;b\n'python -m unittest",
                    "$x = @'\nhi\n'@\npython -m unittest", "Get-ChildItem |\npython -m unittest",
                    "foreach ($i in 1..2) {\npython -m unittest\n}", "$s = 'x\npython -m unittest",
                    "$env:X=1\npython -m unittest $env:Y",
                    'python -X utf8 "C:/p/orchestrator_run.py" -- python -m unittest', ""):
            self.assertIsNone(self.run_hook(self.payload(cmd)), cmd)
        self.assertIsNone(self.run_hook(self.payload("python -m unittest", tool="apply_patch")))
        self.assertIsNone(self.run_hook({"tool_name": "Bash", "tool_input": "python -m unittest"}))
        self.assertIsNone(self.run_hook("not json"))


class SingleModelTests(RelayTestBase):
    extra_cfg = ('[roles]\nexecutor_model = "m"\nexpert_model = "m"\n'
                 'executor_reasoning_effort = "high"\nexpert_reasoning_effort = "high"\n')

    def test_same_model_degrades_to_single_agent(self):
        self.start()
        out = self.escalate()
        self.assertEqual(out["status"], "single_model")
        self.assertFalse(Path(self.argv_log).exists())


class ExpertStrengthTests(RelayTestBase):
    """Never hand work to an expert that is not stronger than what the Desktop thread runs."""
    extra_cfg = ('[roles]\nexecutor_model = "gpt-6.2-sol"\nexpert_model = "gpt-6.2-astra"\n'
                 'expert_reasoning_effort = "xhigh"\nmodel_order = ["gpt-6.2-sol", "gpt-6.2-astra"]\n')

    call_params: dict = {}

    def desktop_turn(self, model, effort):
        """What Codex Desktop attaches to each MCP tools/call (shape seen with Desktop 26.1201)."""
        self.call_params = {"_meta": {"threadId": "t-desktop", "x-codex-turn-metadata": {
            "thread_id": "t-desktop", "requested_model_slug": model + "-wm", "model": model,
            "reasoning_effort": effort, "mainline_thinking_effort": effort}}}

    def _inject(self, kw):
        # the same two internal arguments relay/mcp_server.py adds to every tool call
        kw.setdefault("_thread_id", strength.thread_id_from_call(self.call_params))
        kw.setdefault("_thread_from_call", strength.thread_from_call(self.call_params))
        return kw

    def start(self, **kw):
        return super().start(**self._inject(kw))

    def escalate(self, **kw):
        return super().escalate(**self._inject(kw))

    def test_thread_on_expert_model_at_higher_effort_is_not_downgraded(self):
        self.desktop_turn("gpt-6.2-astra", "max")  # expert is gpt-6.2-astra / xhigh
        started = self.start()
        self.assertEqual(started["expert_check"]["verdict"], "not_stronger")
        self.assertIn("orchestrator_escalate will skip", started["next"])
        out = self.escalate()
        self.assertEqual(out["status"], "skipped_not_stronger")
        self.assertEqual(out["action"], "continue_yourself")
        self.assertIn("do not spawn a sub-agent", out["advice"])  # Desktop once worked around a skip that way
        self.assertIn("gpt-6.2-astra / max", out["tell_user"])
        self.assertIn("do not spawn a sub-agent", started["next"])
        self.assertEqual(out["expert_check"]["thread"]["source"], "MCP call metadata (x-codex-turn-metadata)")
        self.assertFalse(Path(self.argv_log).exists())  # no expert process
        st = tools.orchestrator_status({"workspace": self.ws})
        self.assertEqual(st["escalations_remaining"], 2)

    def test_same_model_same_effort_is_not_an_upgrade(self):
        self.desktop_turn("gpt-6.2-astra", "xhigh")
        self.start()
        self.assertEqual(self.escalate()["status"], "skipped_not_stronger")

    def test_same_model_lower_effort_escalates(self):
        self.desktop_turn("gpt-6.2-astra", "high")
        self.start()
        self.assertEqual(self.escalate()["status"], "completed")

    def test_executor_model_escalates(self):
        self.desktop_turn("gpt-6.2-sol", "ultra")
        self.assertEqual(self.start()["expert_check"]["verdict"], "stronger")
        self.assertEqual(self.escalate()["status"], "completed")

    def test_local_thread_read_fallback(self):
        # no call metadata (e.g. an older CLI): read the calling thread from the local store
        os.environ["FAKE_THREAD"] = "gpt-6.2-astra/max"
        out = self.start(_thread_id="t-cli")
        self.assertEqual(out["expert_check"]["verdict"], "not_stronger")
        self.assertEqual(out["expert_check"]["thread"]["source"], "thread/read")

    def test_unknown_thread_does_not_block(self):
        self.assertEqual(self.start()["expert_check"]["verdict"], "unknown")
        self.assertEqual(self.escalate()["status"], "completed")

    def test_turn_metadata_as_json_string(self):
        params = {"_meta": {"x-codex-turn-metadata": json.dumps({"model": "gpt-6.2-astra",
                                                                  "reasoning_effort": "max"})}}
        got = strength.thread_from_call(params)
        self.assertEqual((got["model"], got["reasoning_effort"]), ("gpt-6.2-astra", "max"))
        self.assertIsNone(strength.thread_from_call({"_meta": {"x-codex-turn-metadata": {}}}))

    def test_compare_rules(self):
        order = ["gpt-6.2-sol", "gpt-6.2-astra"]
        self.assertEqual(strength.compare("gpt-6.2-astra", "max", "gpt-6.2-astra", "max", order)["verdict"],
                         "not_stronger")
        self.assertEqual(strength.compare("gpt-6.2-astra", "max", "gpt-6.2-astra", "ultra", order)["verdict"],
                         "stronger")
        self.assertEqual(strength.compare("gpt-6.2-astra", "low", "gpt-6.2-sol", "ultra", order)["verdict"],
                         "not_stronger")
        self.assertEqual(strength.compare("other-model", "low", "gpt-6.2-astra", "max", order)["verdict"], "unknown")
        self.assertEqual(strength.compare(None, None, "gpt-6.2-astra", "max", order)["verdict"], "unknown")

    def test_thread_id_from_mcp_call(self):
        self.assertEqual(strength.thread_id_from_call({"_meta": {"x-codex-turn-metadata": {"thread_id": "t1"}}}), "t1")
        self.assertEqual(strength.thread_id_from_call({"_meta": {"threadId": "t2"}}), "t2")
        os.environ["CODEX_THREAD_ID"] = "t3"
        self.assertEqual(strength.thread_id_from_call({}), "t3")


class NativeBackendTests(RelayTestBase):
    backend = "native"

    def test_native_spawn_then_handback(self):
        self.start()
        out = self.escalate()
        self.assertEqual(out["status"], "approved")
        self.assertEqual(out["spawn"]["agent_type"], "orchestrator_expert")
        self.assertEqual(out["spawn"]["fork_turns"], "none")
        self.assertFalse(Path(self.argv_log).exists())
        again = self.escalate()
        self.assertEqual(again["status"], "refused")
        Path(self.ws, "calc.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
        res = tools.orchestrator_handback({"workspace": self.ws, "escalation_id": out["escalation_id"],
                                    "expert_result": json.dumps({"status": "solved", "summary": "ok",
                                                                 "handback": {"next_steps": [], "verify_commands": [],
                                                                              "replan_if": []}})})
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["files_changed_in_workspace"], ["calc.py"])
        self.assertIsNone(tools.orchestrator_status({"workspace": self.ws})["in_flight"])


class McpProtocolTests(RelayTestBase):
    def test_stdio_round_trip(self):
        p = subprocess.Popen([sys.executable, str(ROOT / "orchestrator_mcp.py")], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "orchestrator_status", "arguments": {"workspace": self.ws}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "orchestrator_status", "arguments": {"workspace": "relative/path"}}},
        ]
        out, err = p.communicate("\n".join(json.dumps(m) for m in msgs) + "\n", timeout=60)
        replies = {r["id"]: r for r in map(json.loads, out.splitlines())}
        self.assertEqual(replies[1]["result"]["serverInfo"]["name"], "codex-orchestrator")
        names = sorted(t["name"] for t in replies[2]["result"]["tools"])
        self.assertEqual(names, ["orchestrator_audit", "orchestrator_escalate", "orchestrator_finish",
                                 "orchestrator_handback", "orchestrator_index", "orchestrator_issue",
                                 "orchestrator_observe", "orchestrator_record", "orchestrator_runs",
                                 "orchestrator_start", "orchestrator_status"])
        self.assertFalse(replies[3]["result"]["isError"])
        self.assertTrue(replies[4]["result"]["isError"])

    def test_turn_metadata_reaches_the_check_over_stdio(self):
        """Desktop's x-codex-turn-metadata on tools/call decides the expert check end to end."""
        meta = {"threadId": "t-desk", "x-codex-turn-metadata": {"model": "gpt-6.2-astra", "reasoning_effort": "max"}}
        start = {"workspace": self.ws, "goal": "g", "acceptance_criteria": ["c"], "plan": ["fix-f"]}
        esc = {"workspace": self.ws, "reason": "explicit_request", "step": "fix-f",
               "question": "Please write the unit tests for f in calc.py",
               "deliverable": "patch", "completed": [], "failed_attempts": [], "blockers": "b",
               "relevant_files": ["calc.py"], "verification_commands": ["python -c 0"]}
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "orchestrator_start", "arguments": start, "_meta": meta}},
        ]
        p = subprocess.Popen([sys.executable, str(ROOT / "orchestrator_mcp.py")], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        p.stdin.write("\n".join(json.dumps(m) for m in msgs) + "\n")
        p.stdin.flush()
        first = [json.loads(p.stdout.readline()) for _ in range(2)]  # start must finish before escalate
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                  "params": {"name": "orchestrator_escalate", "arguments": esc, "_meta": meta}}) + "\n")
        out, _ = p.communicate(timeout=60)
        replies = {r["id"]: r for r in first + [json.loads(x) for x in out.splitlines()]}
        started = json.loads(replies[2]["result"]["content"][0]["text"])
        self.assertEqual(started["expert_check"]["verdict"], "not_stronger")
        text = replies[3]["result"]["content"][0]["text"]
        self.assertFalse(replies[3]["result"]["isError"], text)
        escalated = json.loads(text)
        self.assertEqual(escalated["status"], "skipped_not_stronger")
        self.assertFalse(Path(self.argv_log).exists())

    def test_full_flow_over_stdio(self):
        """start -> 2 failed verifications -> escalate (expert subprocess) -> pass -> finish, all via MCP."""
        p = subprocess.Popen([sys.executable, str(ROOT / "orchestrator_mcp.py")], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        seq = iter(range(100, 200))

        def call(name, **args):
            mid = next(seq)
            p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mid, "method": "tools/call",
                                      "params": {"name": name, "arguments": {"workspace": self.ws, **args}}}) + "\n")
            p.stdin.flush()
            while True:
                msg = json.loads(p.stdout.readline())
                if msg.get("id") == mid:
                    res = msg["result"]
                    self.assertFalse(res["isError"], res["content"][0]["text"])
                    return json.loads(res["content"][0]["text"])

        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n")
        p.stdin.flush()
        p.stdout.readline()
        call("orchestrator_start", goal="g", acceptance_criteria=["f(1)==2"], plan=["fix-f"])
        fail = dict(step="fix-f", kind="verification", outcome="fail", summary="s", evidence="AssertionError")
        call("orchestrator_record", **fail)
        self.assertEqual(call("orchestrator_record", **fail)["action"], "escalate")
        esc = call("orchestrator_escalate", reason="repeated_failure", step="fix-f", deliverable="patch",
                   question="Fix f so that f(1) returns 2 without breaking callers.",
                   failed_attempts=["a"], blockers="b", relevant_files=["calc.py"])
        self.assertEqual(esc["status"], "completed")
        self.assertEqual(esc["files_changed_in_workspace"], ["calc.py"])
        call("orchestrator_record", step="fix-f", kind="verification", outcome="pass", summary="ok")
        fin = call("orchestrator_finish", outcome="completed",
                   acceptance_results=[{"criterion": "f(1)==2", "passed": True}])
        self.assertIn("Expert: 1 run(s)", fin["usage_lines"][0])
        p.stdin.close()
        p.wait(timeout=30)
        p.stdout.close()
        p.stderr.close()


class SettingsTests(unittest.TestCase):
    """Control panel back end: the switch and default models. Codex config writes go to the fake app-server."""

    def setUp(self):
        from relay import settings
        self.settings = settings
        self.tmp = tempfile.mkdtemp(prefix="relay-settings-")
        self.home = Path(self.tmp, "codex-home")
        (self.home / "skills" / "orchestrator").mkdir(parents=True)
        (self.home / "skills" / "orchestrator" / "SKILL.md").write_text("x", encoding="utf-8")
        (self.home / "agents").mkdir()
        shutil.copyfile(ROOT / "agents" / "orchestrator_expert.toml", self.home / "agents" / "orchestrator_expert.toml")
        self.relay_toml = Path(self.tmp, "relay.toml")
        shutil.copyfile(ROOT / "config" / "orchestrator.example.toml", self.relay_toml)
        self.log = Path(self.tmp, "appserver.jsonl")
        self.env_backup = dict(os.environ)
        os.environ.update({"CODEX_HOME": str(self.home), "RELAY_CONFIG": str(self.relay_toml),
                           "FAKE_APPSERVER_LOG": str(self.log),
                           "RELAY_CODEX_COMMAND": json.dumps([sys.executable, FAKE])})
        self.saved = settings.CONFIG_TOML
        settings.CONFIG_TOML = self.relay_toml

    def tearDown(self):
        self.settings.CONFIG_TOML = self.saved
        os.environ.clear()
        os.environ.update(self.env_backup)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def codex_config(self, extra=""):
        (self.home / "config.toml").write_text(
            'model = "gpt-6.2-astra"\nmodel_reasoning_effort = "xhigh"\n' + extra
            + "\n[mcp_servers.orchestrator]\ncommand = 'python'\n", encoding="utf-8")

    def requests(self):
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    def test_status_reflects_server_and_skill_switches(self):
        self.codex_config()
        self.assertTrue(self.settings.status()["enabled"])
        self.codex_config(extra="[[skills.config]]\npath = '" + str(self.home / "skills" / "orchestrator" / "SKILL.md") + "'\nenabled = false\n")
        st = self.settings.status()
        self.assertFalse(st["enabled"])
        self.assertTrue(st["server_enabled"])
        (self.home / "config.toml").write_text('model = "x"\n', encoding="utf-8")
        self.assertFalse(self.settings.status()["installed"])

    def test_switch_uses_codex_writer_and_touches_only_orchestrator(self):
        self.codex_config()
        for on in (False, True):
            if self.log.exists():
                self.log.unlink()
            self.settings.set_enabled(on)
            reqs = self.requests()
            self.assertEqual(reqs[0], {"method": "skills/config/write",
                                       "params": {"path": str(self.home / "skills" / "orchestrator" / "SKILL.md"), "enabled": on}})
            self.assertEqual(reqs[1]["method"], "config/batchWrite")
            self.assertEqual(reqs[1]["params"]["edits"],
                             [{"keyPath": "mcp_servers.orchestrator.enabled", "mergeStrategy": "upsert", "value": on}])

    def test_switch_refuses_when_not_installed(self):
        (self.home / "config.toml").write_text('model = "x"\n', encoding="utf-8")
        with self.assertRaises(RuntimeError):
            self.settings.set_enabled(True)
        self.assertEqual(self.requests(), [])

    def test_set_expert_edits_relay_toml_and_agent(self):
        import tomllib
        self.codex_config()
        before = self.relay_toml.read_text(encoding="utf-8")
        st = self.settings.set_expert("gpt-6.1-terra", "xhigh")
        after = self.relay_toml.read_text(encoding="utf-8")
        self.assertEqual((st["roles"]["expert_model"], st["roles"]["expert_reasoning_effort"]), ("gpt-6.1-terra", "xhigh"))
        self.assertEqual(st["roles"]["executor_model"], "gpt-6.2-sol")  # untouched
        # comments and other sections survive; only the two expert lines changed
        changed = [a for a, b in zip(after.splitlines(), before.splitlines()) if a != b]
        self.assertEqual(len(changed), 2, changed)
        self.assertEqual(len(after.splitlines()), len(before.splitlines()))
        agent = tomllib.loads((self.home / "agents" / "orchestrator_expert.toml").read_text(encoding="utf-8"))
        self.assertEqual((agent["model"], agent["model_reasoning_effort"]), ("gpt-6.1-terra", "xhigh"))
        self.assertIn("developer_instructions", agent)
        self.assertEqual(self.requests(), [])  # Codex's own config is not touched
        with self.assertRaises(ValueError):
            self.settings.set_expert("bad model", "high")
        with self.assertRaises(ValueError):
            self.settings.set_expert("gpt-6.1-terra", "turbo")
        self.assertEqual(self.relay_toml.read_text(encoding="utf-8"), after)

    def test_list_models_from_catalog(self):
        models = self.settings.list_models()
        self.assertEqual([m["id"] for m in models], ["m-small", "m-big"])
        self.assertEqual(models[1]["efforts"], ["high", "xhigh"])

    def plugin_config(self, enabled=True):
        (self.home / "skills" / "orchestrator" / "SKILL.md").unlink()
        (self.home / "config.toml").write_text(
            'model = "x"\n\n[plugins."orchestrator@codex-orchestrator"]\nenabled = ' + ("true" if enabled else "false")
            + '\n\n[marketplaces.codex-orchestrator]\nsource_type = "local"\nsource = "C:/src"\n',
            encoding="utf-8")

    def test_plugin_mode_status_and_switch(self):
        self.plugin_config(enabled=False)
        st = self.settings.status()
        self.assertEqual((st["installed"], st["mode"], st["plugin_id"], st["enabled"]),
                         (True, "plugin", "orchestrator@codex-orchestrator", False))
        self.settings.set_enabled(True)
        # Plugin mode: one config write, no skills/config entry (the plugin owns its skill).
        self.assertEqual(self.requests(), [{"method": "config/batchWrite", "params": {
            "edits": [{"keyPath": "plugins.orchestrator@codex-orchestrator.enabled", "mergeStrategy": "upsert", "value": True}],
            "reloadUserConfig": True}}])

    def test_panel_options_write_user_config(self):
        st = self.settings.set_options(light_small_tasks=False, escalation_mode="balanced")
        self.assertFalse(st["light_small_tasks"])
        self.assertEqual(st["escalation_mode"], "balanced")
        text = self.relay_toml.read_text(encoding="utf-8")  # the settings file in use (CONFIG_TOML)
        self.assertIn("light_small_tasks = false", text)
        self.assertIn('escalation_mode = "balanced"', text)
        st = self.settings.set_options(light_small_tasks=True)
        self.assertTrue(st["light_small_tasks"])
        self.assertEqual(st["escalation_mode"], "balanced")
        with self.assertRaises(ValueError):
            self.settings.set_options(escalation_mode="wild")

    def test_last_task_summary_finds_newest_finished_task(self):
        ws = Path(self.tmp, "proj")
        for tid, at in (("t-old", "2026-12-01T10:00:00+0000"), ("t-new", "2026-12-02T10:00:00+0000")):
            d = ws / ".relay" / "tasks" / tid
            d.mkdir(parents=True)
            d.joinpath("state.json").write_text(json.dumps({
                "task_id": tid, "status": "finished", "goal": "g " + tid,
                "finish": {"outcome": "completed", "at": at},
                "expert_usage_totals": {"runs": 0}, "observation": {}}), encoding="utf-8")
        day = self.home / "sessions" / "2026" / "12" / "02"
        day.mkdir(parents=True)
        day.joinpath("rollout-x-01eeeeee-0000-7000-8000-000000000005.jsonl").write_text(
            json.dumps({"type": "session_meta", "payload": {"cwd": str(ws)}}) + "\n", encoding="utf-8")
        s = self.settings.last_task_summary()
        self.assertEqual(s["task_id"], "t-new")
        self.assertEqual(s["goal"], "g t-new")
        self.assertIsInstance(s["usage_lines"], list)

    def test_auto_approve_only_touches_the_plugin_server(self):
        self.plugin_config(enabled=True)
        self.assertFalse(self.settings.status()["auto_approve"])
        self.settings.set_auto_approve(True)
        self.assertEqual(self.requests(), [{"method": "config/batchWrite", "params": {
            "edits": [{"keyPath": "plugins.orchestrator@codex-orchestrator.mcp_servers.orchestrator"
                                  ".default_tools_approval_mode", "mergeStrategy": "upsert", "value": "approve"}],
            "reloadUserConfig": True}}])
        (self.home / "config.toml").write_text(
            '[plugins."orchestrator@codex-orchestrator"]\nenabled = true\n\n'
            '[plugins."orchestrator@codex-orchestrator".mcp_servers.orchestrator]\n'
            'default_tools_approval_mode = "approve"\n', encoding="utf-8")
        self.assertTrue(self.settings.status()["auto_approve"])

    def test_both_registrations_are_reported_and_switched_together(self):
        self.codex_config(extra='\n[plugins."orchestrator@codex-orchestrator"]\nenabled = true\n')
        self.assertEqual(self.settings.status()["mode"], "both")
        self.settings.set_enabled(False)
        reqs = self.requests()
        self.assertEqual([r["method"] for r in reqs], ["skills/config/write", "config/batchWrite"])
        self.assertEqual([e["keyPath"] for e in reqs[1]["params"]["edits"]],
                         ["plugins.orchestrator@codex-orchestrator.enabled", "mcp_servers.orchestrator.enabled"])

    def test_install_and_uninstall_plugin_use_codex_api(self):
        self.plugin_config()
        self.settings.install_plugin("C:/src/codex-orchestrator")
        self.settings.uninstall_plugin()
        reqs = self.requests()
        self.assertEqual([r["method"] for r in reqs],
                         ["marketplace/add", "plugin/install", "plugin/uninstall", "marketplace/remove"])
        self.assertEqual(reqs[0]["params"], {"source": "C:/src/codex-orchestrator"})
        self.assertEqual(reqs[1]["params"]["pluginName"], "orchestrator")
        self.assertEqual(Path(reqs[1]["params"]["marketplacePath"]),
                         Path("C:/src/codex-orchestrator/.agents/plugins/marketplace.json"))
        self.assertEqual(reqs[2]["params"], {"pluginId": "orchestrator@codex-orchestrator"})

    def test_user_config_is_seeded_outside_the_code(self):
        from relay import config
        self.settings.CONFIG_TOML = None
        del os.environ["RELAY_CONFIG"]
        path = self.settings.ensure_user_config()
        self.assertEqual(path, self.home / "orchestrator" / "orchestrator.toml")
        self.settings.set_expert("gpt-6.1-terra", "low")
        self.assertIn(path, config.candidate_paths(None))
        self.assertEqual(config.load(None).source, str(path))
        self.assertEqual(config.load(None).roles["expert_model"], "gpt-6.1-terra")

    def test_relay_era_install_is_reported_and_replaced(self):
        (self.home / "skills" / "orchestrator" / "SKILL.md").unlink()
        (self.home / "skills" / "relay").mkdir()
        (self.home / "skills" / "relay" / "SKILL.md").write_text("x", encoding="utf-8")
        (self.home / "config.toml").write_text(
            'model = "x"\n\n[plugins."relay@codex-relay"]\nenabled = true\n\n'
            '[marketplaces.codex-relay]\nsource_type = "local"\nsource = "C:/src"\n\n'
            "[mcp_servers.relay]\ncommand = 'python'\n", encoding="utf-8")
        st = self.settings.status()
        self.assertFalse(st["installed"])  # the relay-era names are not the current plugin
        self.assertEqual(st["legacy"][:3], ["plugin relay@codex-relay", "marketplace codex-relay",
                                            "[mcp_servers.relay]"])
        self.settings.install_plugin("C:/src/codex-orchestrator")
        reqs = self.requests()
        self.assertEqual([(r["method"], r["params"]) for r in reqs[:2]],
                         [("plugin/uninstall", {"pluginId": "relay@codex-relay"}),
                          ("marketplace/remove", {"marketplaceName": "codex-relay"})])
        self.assertEqual([r["method"] for r in reqs[2:]], ["marketplace/add", "plugin/install"])

    def test_relay_era_settings_carry_over_with_renamed_values(self):
        import tomllib
        from relay import config
        self.settings.CONFIG_TOML = None
        old = self.home / "relay" / "relay.toml"
        old.parent.mkdir()
        old.write_text('[roles]\nexpert_model = "x-old"\n\n[expert]\nmcp_server_name = "relay"\n'
                       'native_agent_type = "relay_expert"\n', encoding="utf-8")
        os.environ["RELAY_CONFIG"] = str(old)
        loaded = config.load(None)  # old files (also per-project ones) are read with the new names
        self.assertEqual((loaded.expert["mcp_server_name"], loaded.expert["native_agent_type"]),
                         ("orchestrator", "orchestrator_expert"))
        del os.environ["RELAY_CONFIG"]
        path = self.settings.ensure_user_config()
        new = tomllib.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(new["roles"]["expert_model"], "x-old")
        self.assertEqual(new["expert"], {"mcp_server_name": "orchestrator", "native_agent_type": "orchestrator_expert"})


class PluginLayoutTests(unittest.TestCase):
    """The plugin manifests point at files that exist, and the expert switches the plugin off."""

    def test_manifests(self):
        from relay import config
        plugin = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".agents" / "plugins" / "marketplace.json").read_text(encoding="utf-8"))
        mcp = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(f'{plugin["name"]}@{market["name"]}', config.PLUGIN_ID)
        self.assertEqual(market["plugins"][0]["name"], plugin["name"])
        self.assertTrue((ROOT / plugin["skills"] / "orchestrator" / "SKILL.md").is_file())
        self.assertTrue((ROOT / plugin["mcpServers"]).is_file())
        self.assertTrue((ROOT / plugin["interface"]["logo"]).is_file())
        server = mcp["mcpServers"][config.DEFAULTS["expert"]["mcp_server_name"]]
        self.assertTrue((ROOT / server["args"][-1]).is_file())
        import relay
        self.assertEqual(plugin["version"], relay.__version__)

    def test_running_plugin_id(self):
        from relay import config
        saved = config.REPO_ROOT
        try:
            config.REPO_ROOT = Path("C:/Users/u/.codex/plugins/cache/codex-orchestrator/orchestrator/0.3.0")
            self.assertEqual(config.running_plugin_id(), "orchestrator@codex-orchestrator")
            config.REPO_ROOT = Path("D:/Orchestrator")
            self.assertIsNone(config.running_plugin_id())
        finally:
            config.REPO_ROOT = saved

    def test_auto_mode_is_visible_to_the_model(self):
        """Plugin on = orchestrator mode on: the skill may be picked without $orchestrator, and the
        server's rule fits in the ~250 characters of instructions Codex shows the model."""
        from relay.mcp_server import INSTRUCTIONS
        policy = (ROOT / "skill" / "orchestrator" / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("allow_implicit_invocation: true", policy)
        skill = (ROOT / "skill" / "orchestrator" / "SKILL.md").read_text(encoding="utf-8")
        description = skill.split("description:", 1)[1].split("\n", 1)[0]
        self.assertIn("automatically, without being asked", description)
        self.assertIn("Not for pure questions", description)
        visible = INSTRUCTIONS[:250]
        for needle in ("ON by default", "`orchestrator` skill", "orchestrator_start", "pure questions", "workspace"):
            self.assertIn(needle, visible)
        expert = (ROOT / "agents" / "orchestrator_expert.toml").read_text(encoding="utf-8")
        self.assertIn("does not apply to you", expert)
        self.assertIn("run wrapper the handoff names", expert)

    def test_expert_disables_the_plugin(self):
        from relay import config, expert
        cmd = expert.build_command(["codex"], config.load(None), "D:/w", "advice", Path("D:/w/last.json"))
        self.assertIn("plugins.orchestrator@codex-orchestrator.enabled=false", cmd)


if __name__ == "__main__":
    unittest.main()
