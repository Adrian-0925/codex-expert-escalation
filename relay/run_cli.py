"""Run wrapper the Codex thread calls in its own shell (so the command keeps the thread's sandbox):

    python -X utf8 <plugin>/orchestrator_run.py [--step NAME] [--strategy TEXT] [--reproduce] [--repeat N]
        [--timeout SEC] -- <command...>

It runs the command to completion in the current directory, saves the full raw log under
.relay/runs/<run_id>/, prints a structured view for known formats (first version: python -m
unittest) and the raw output unchanged otherwise, and exits with the command's own exit code.
With an active orchestrator task and --step it also records the verification and tracks issues.
--repeat N runs the command N times in a row (a flakiness check) and reports which failures came
back every time and which only sometimes; it is recorded as a note, never as failed verifications.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import issues, runs
from .state import Store, atomic_write


USAGE = ("usage: orchestrator_run.py [--step NAME] [--strategy TEXT] [--reproduce] [--repeat N] [--timeout SEC] "
         "-- <command ...>")
MAX_REPEAT = 10


def _project_root(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / ".relay").is_dir() or (p / ".git").exists():
            return p
    return start


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" not in argv:
        print(USAGE, file=sys.stderr)
        return 2
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(prog="orchestrator_run.py")
    ap.add_argument("--step")
    ap.add_argument("--strategy", help="What is different about this attempt (for repeat detection).")
    ap.add_argument("--reproduce", action="store_true",
                    help="This run only reproduces a known failure before any fix: record it as a note, not as a "
                         "failed verification (issues are still tracked).")
    ap.add_argument("--repeat", type=int, default=1,
                    help=f"Run the command N times in a row (2-{MAX_REPEAT}) to check for flaky failures; "
                         "recorded as a note, not as failed verifications.")
    ap.add_argument("--timeout", type=float)
    ap.add_argument("--workspace", help="Project root; default: nearest folder with .relay or .git.")
    a = ap.parse_args(opts)
    if not cmd:
        print("no command given after --", file=sys.stderr)
        return 2
    if not 1 <= a.repeat <= MAX_REPEAT:
        print(f"--repeat must be between 1 and {MAX_REPEAT}", file=sys.stderr)
        return 2
    cwd = Path.cwd()
    ws = Path(a.workspace).resolve() if a.workspace else _project_root(cwd)
    store = Store(str(ws))
    task_id = store.active_task_id()
    store.ensure_gitignore()
    threshold = 2
    if task_id:
        try:
            threshold = int((store.load(task_id).get("budget") or {}).get("max_failed_verifications_per_step", 2))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            threshold = 2
    results = []
    for _ in range(a.repeat):
        meta = runs.execute(cwd, cmd, timeout=a.timeout, task_id=task_id, step=a.step)
        parsed = runs.analyse(cwd, meta)
        summary = None
        if parsed is not None and meta.get("log_saved"):
            summary = issues.observe_run(ws, meta, parsed, strategy=a.strategy, threshold=threshold)
        results.append((meta, parsed, summary))
    meta, parsed, summary = results[0] if a.repeat > 1 else results[-1]
    extra: list[str] = []
    if a.repeat > 1:
        if summary is not None:  # the first run's issue line (later runs are reruns of the same code)
            extra += [line for line in issues.summary_lines(summary) if not line.startswith("advice:")]
        extra += _repeat_lines(results)
        last = results[-1][2]
        if last is not None:
            extra += [line for line in issues.summary_lines(last) if line.startswith("advice:")]
    elif summary is not None:
        extra += issues.summary_lines(summary)
        if summary["stale"] and not task_id:
            extra.append("advice: no orchestrator task is active (light mode). Call orchestrator_start now, saying "
                         "what you tried, so this can be diagnosed properly or escalated.")
    if task_id and a.step:
        if a.repeat > 1:
            extra += _record(ws, meta, parsed, note=f"flakiness check: {a.repeat} runs (see the repeat lines)")
        else:
            rerun = _only_reruns(summary)
            extra += _record(ws, meta, parsed, reproduce=a.reproduce,
                             note="rerun of unchanged code (not a new fix attempt)" if rerun and not a.reproduce
                             else None)
    # Raw output keeps its own CRLFs; text-mode stdout would turn each into CR CR LF on Windows.
    text = re.sub(r"\r+\n", "\n", runs.render(meta, parsed, extra))
    sys.stdout.write(text + "\n")
    sys.stdout.flush()
    for i, (m, _, _) in enumerate(results):
        if m.get("log_saved"):
            m["shown_bytes"] = len(text.encode("utf-8")) + 1 if m is meta else 0
            if a.repeat > 1:
                m["repeat"] = {"index": i + 1, "of": a.repeat}
            atomic_write(Path(m["raw_log"]).parent / "meta.json", json.dumps(m, ensure_ascii=False, indent=2))
    try:
        from .config import load
        wf = load(str(ws)).workflow
        runs.prune(ws, int(wf.get("run_log_keep_runs", 50)), float(wf.get("run_log_keep_days", 14)), task_id)
    except Exception:  # noqa: BLE001 - housekeeping must never change the command's result
        pass
    codes = [m.get("exit_code") for m, _, _ in results]
    bad = next((c for c in codes if c != 0), 0)
    return bad if isinstance(bad, int) else 1


def _failing(parsed: dict | None) -> set[str] | None:
    """Names of the failing tests in one run, or None when the output could not be parsed."""
    if parsed is None:
        return None
    return {f"{b['kind']}: {b['test']}" for b in parsed["failures_detail"]}


def _repeat_lines(results: list) -> list[str]:
    """One line per extra run, then the verdict of the flakiness check."""
    n = len(results)
    sets = [_failing(p) for _, p, _ in results]
    lines = []
    for i, ((m, _, _), fs) in enumerate(zip(results, sets), start=1):
        if i == 1:
            continue
        if fs is None:
            same = "output not parsed (see its raw log)"
        elif fs == sets[0]:
            same = "same failures as run 1" if fs else "passed, like run 1" if sets[0] == set() else "passed"
        else:
            same = f"{len(fs)} failing ({', '.join(sorted(fs)[:5])}{' ...' if len(fs) > 5 else ''})"
        lines.append(f"repeat {i}/{n}: run {m['run_id']}, exit {m.get('exit_code')}: {same}")
    if any(fs is None for fs in sets):
        lines.append(f"repeat verdict: {n} runs, exit codes {[m.get('exit_code') for m, _, _ in results]}; "
                     "some output could not be parsed, compare the raw logs with orchestrator_runs.")
        return lines
    always = set.intersection(*sets)
    sometimes = set.union(*sets) - always
    if not always and not sometimes:
        lines.append(f"repeat verdict: all {n} runs passed.")
        return lines
    if always:
        lines.append(f"repeat verdict: failed in every one of {n} runs, so not flaky: "
                     f"{', '.join(sorted(always)[:5])}. Fix the cause; do not rerun it again.")
    if sometimes:
        counts = {t: sum(1 for fs in sets if t in fs) for t in sometimes}
        shown = ", ".join(f"{t} ({c}/{n})" for t, c in sorted(counts.items())[:5])
        lines.append(f"repeat verdict: flaky, failing in only some of {n} runs: {shown}.")
    return lines


def _only_reruns(summary: dict | None) -> bool:
    """True when every failure in this run is a plain rerun of unchanged code."""
    if not summary or not summary.get("verdicts"):
        return False
    return all(v == "no_code_change" for v in summary["verdicts"].values())


def _record(ws: Path, meta: dict, parsed: dict | None, reproduce: bool = False,
            note: str | None = None) -> list[str]:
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
            "workspace": str(ws), "step": meta["step"], "kind": "note" if reproduce or note else "verification",
            "outcome": "info" if reproduce or note else outcome,
            "summary": f"run {meta['run_id']}: exit {meta.get('exit_code')}, {meta.get('status')}"
                       + (f" ({note})" if note else ""),
            "command": " ".join(meta["command"])[:500], "evidence": evidence or f"raw log {meta.get('raw_log')}"})
    except Exception as exc:  # noqa: BLE001 - recording must not hide the run's output
        return [f"(not recorded in the task: {exc})"]
    if note:
        return [f"recorded: step '{meta['step']}' as a note, not a failed verification: {note}."]
    if reproduce:
        return [f"recorded: step '{meta['step']}' reproduction (not a failed verification; exit "
                f"{meta.get('exit_code')}). Fix the cause, then run again without --reproduce."]
    return [f"recorded: step '{meta['step']}' verification {outcome} -> action {r['action']}: {r['advice']}"]


if __name__ == "__main__":
    sys.exit(main())
