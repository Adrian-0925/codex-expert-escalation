"""Run wrapper the Codex thread calls in its own shell (so the command keeps the thread's sandbox):

    python -X utf8 <plugin>/orchestrator_run.py [--step NAME] [--strategy TEXT] [--reproduce] [--timeout SEC] -- <command...>

It runs the command to completion in the current directory, saves the full raw log under
.relay/runs/<run_id>/, prints a structured view for known formats (first version: python -m
unittest) and the raw output unchanged otherwise, and exits with the command's own exit code.
With an active orchestrator task and --step it also records the verification and tracks issues.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import issues, runs
from .state import Store, atomic_write


def _project_root(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / ".relay").is_dir() or (p / ".git").exists():
            return p
    return start


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" not in argv:
        print("usage: orchestrator_run.py [--step NAME] [--strategy TEXT] [--reproduce] [--timeout SEC] -- <command ...>",
              file=sys.stderr)
        return 2
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(prog="orchestrator_run.py")
    ap.add_argument("--step")
    ap.add_argument("--strategy", help="What is different about this attempt (for repeat detection).")
    ap.add_argument("--reproduce", action="store_true",
                    help="This run only reproduces a known failure before any fix: record it as a note, not as a "
                         "failed verification (issues are still tracked).")
    ap.add_argument("--timeout", type=float)
    ap.add_argument("--workspace", help="Project root; default: nearest folder with .relay or .git.")
    a = ap.parse_args(opts)
    if not cmd:
        print("no command given after --", file=sys.stderr)
        return 2
    cwd = Path.cwd()
    ws = Path(a.workspace).resolve() if a.workspace else _project_root(cwd)
    store = Store(str(ws))
    task_id = store.active_task_id()
    store.ensure_gitignore()
    meta = runs.execute(cwd, cmd, timeout=a.timeout, task_id=task_id, step=a.step) if cwd == ws else \
        runs.execute(cwd, cmd, timeout=a.timeout, task_id=task_id, step=a.step)
    parsed = runs.analyse(cwd, meta)
    extra: list[str] = []
    budget = {}
    if task_id:
        try:
            budget = store.load(task_id).get("budget") or {}
        except (OSError, json.JSONDecodeError):
            budget = {}
    if parsed is not None and meta.get("log_saved"):
        s = issues.observe_run(ws, meta, parsed, strategy=a.strategy,
                               threshold=int(budget.get("max_failed_verifications_per_step", 2)))
        extra += issues.summary_lines(s)
        if s["stale"] and not task_id:
            extra.append("advice: no orchestrator task is active (light mode). Call orchestrator_start now, saying "
                         "what you tried, so this can be diagnosed properly or escalated.")
    if task_id and a.step:
        extra += _record(ws, meta, parsed, reproduce=a.reproduce)
    # Raw output keeps its own CRLFs; text-mode stdout would turn each into CR CR LF on Windows.
    text = re.sub(r"\r+\n", "\n", runs.render(meta, parsed, extra))
    sys.stdout.write(text + "\n")
    sys.stdout.flush()
    if meta.get("log_saved"):
        meta["shown_bytes"] = len(text.encode("utf-8")) + 1
        atomic_write(Path(meta["raw_log"]).parent / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    try:
        from .config import load
        wf = load(str(ws)).workflow
        runs.prune(ws, int(wf.get("run_log_keep_runs", 50)), float(wf.get("run_log_keep_days", 14)), task_id)
    except Exception:  # noqa: BLE001 - housekeeping must never change the command's result
        pass
    code = meta.get("exit_code")
    return code if isinstance(code, int) else 1


def _record(ws: Path, meta: dict, parsed: dict | None, reproduce: bool = False) -> list[str]:
    from . import tools  # imported late: tools imports a lot and is only needed inside a task
    if meta.get("status") != "completed":
        outcome = "fail"
    elif parsed is not None:
        outcome = "pass" if parsed["status"] == "passed" else "fail"
    else:
        outcome = "pass" if meta.get("exit_code") == 0 else "fail"
    evidence = ""
    if parsed is not None and parsed["failures_detail"]:
        evidence = "\n".join(f"{b['kind']}: {b['test']}: {b['message']}" for b in parsed["failures_detail"][:10])
    elif parsed is not None:
        evidence = parsed["summary_line"]
    try:
        r = tools.orchestrator_record({
            "workspace": str(ws), "step": meta["step"], "kind": "note" if reproduce else "verification",
            "outcome": "info" if reproduce else outcome,
            "summary": f"run {meta['run_id']}: exit {meta.get('exit_code')}, {meta.get('status')}",
            "command": " ".join(meta["command"])[:500], "evidence": evidence or f"raw log {meta.get('raw_log')}"})
    except Exception as exc:  # noqa: BLE001 - recording must not hide the run's output
        return [f"(not recorded in the task: {exc})"]
    if reproduce:
        return [f"recorded: step '{meta['step']}' reproduction (not a failed verification; exit "
                f"{meta.get('exit_code')}). Fix the cause, then run again without --reproduce."]
    return [f"recorded: step '{meta['step']}' verification {outcome} -> action {r['action']}: {r['advice']}"]


if __name__ == "__main__":
    sys.exit(main())
