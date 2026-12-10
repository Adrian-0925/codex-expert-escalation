"""Plugin on vs off on one benchmark task, headless through `codex exec` (spends real quota).

    python -X utf8 scripts/bench_exec.py --runs-dir D:\\orchestrator-bench --conditions on,off --repeat 1

Each run copies the fixture (default examples/bench-shipping) into a fresh git repo, runs
`codex exec --json --ephemeral` with the same model, effort and prompt, then checks the result
with the fixture's own test suite. `off` switches the plugin off with -c, nothing else differs.
--ephemeral keeps the runs out of Codex's session history, so later runs cannot recall earlier ones.

Per run it records, from the JSON event stream: tokens as reported by Codex (input, cached input,
output, reasoning), the number of shell commands, their output bytes, how many were test runs
and how many went through the run wrapper, orchestrator tool calls, and wall time. Results are
appended to <runs-dir>/results.jsonl; --summary prints a table from that file without running.
Tokens are not plan quota: how cached input counts against a plan is not public.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay import codex_cli  # noqa: E402
from relay.config import PLUGIN_ID  # noqa: E402

PROMPT = ("Some tests in this project are failing. Find the causes, fix them, and get all the tests passing. "
          "Do not change the tests.")


# A test run: the run wrapper, or a test runner started directly (not a search for the word).
TEST_RUN = re.compile(r"orchestrator_run\.py|-m\s+(unittest|pytest)\b|\bpytest\b(?!['\"|])")


def git(ws: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(ws), *args], check=True, capture_output=True, text=True).stdout


def fresh_workspace(fixture: Path, dest: Path) -> None:
    shutil.copytree(fixture, dest, ignore=shutil.ignore_patterns("__pycache__", ".relay"))
    git(dest, "init", "-q")
    git(dest, "config", "user.email", "bench@example.invalid")
    git(dest, "config", "user.name", "bench")
    git(dest, "add", ".")
    git(dest, "commit", "-q", "-m", "start")


def parse_events(lines: list[str]) -> dict:
    usage = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "reasoning_output_tokens": 0}
    out = {"turns": 0, "commands": 0, "command_output_bytes": 0, "test_runs": 0, "test_output_bytes": 0,
           "wrapper_runs": 0, "mcp_calls": [], "nonzero_exits": 0, "file_changes": 0, "errors": []}
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        t = ev.get("type", "")
        if t == "turn.completed":
            out["turns"] += 1
            for k in usage:
                if isinstance((ev.get("usage") or {}).get(k), int):
                    usage[k] += ev["usage"][k]
        elif t in ("error", "turn.failed"):
            out["errors"].append(str(ev.get("message") or ev.get("error"))[:300])
        elif t == "item.completed":
            it = ev.get("item") or {}
            kind = it.get("type") or it.get("item_type")
            if kind == "command_execution":
                cmd = it.get("command") or ""
                cmd = cmd if isinstance(cmd, str) else " ".join(cmd)
                size = len((it.get("aggregated_output") or "").encode("utf-8"))
                out["commands"] += 1
                out["command_output_bytes"] += size
                if it.get("exit_code") not in (0, None):
                    out["nonzero_exits"] += 1
                if TEST_RUN.search(cmd):
                    out["test_runs"] += 1
                    out["test_output_bytes"] += size
                if "orchestrator_run.py" in cmd:
                    out["wrapper_runs"] += 1
            elif kind == "mcp_tool_call":
                out["mcp_calls"].append(it.get("tool") or it.get("name"))
            elif kind == "file_change":
                out["file_changes"] += 1
    out["usage"] = usage
    out["uncached_input_tokens"] = usage["input_tokens"] - usage["cached_input_tokens"]
    return out


def run_once(codex: list[str], fixture: Path, runs_dir: Path, cond: str, model: str, effort: str,
             timeout: float) -> dict:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    ws = runs_dir / f"{stamp}-{cond}"
    fresh_workspace(fixture, ws)
    cmd = codex + ["exec", "--json", "--ephemeral", "-m", model, "-c", f'model_reasoning_effort="{effort}"',
                   "-s", "workspace-write", "-c", 'approval_policy="never"', "-C", str(ws), "--skip-git-repo-check"]
    if cond == "off":
        cmd += ["-c", f"plugins.{PLUGIN_ID}.enabled=false"]
    cmd.append("-")
    started = time.monotonic()
    p = subprocess.run(cmd, input=PROMPT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    seconds = round(time.monotonic() - started, 1)
    (ws.parent / f"{ws.name}.events.jsonl").write_text(p.stdout, encoding="utf-8")
    r = parse_events(p.stdout.splitlines())
    check = subprocess.run([sys.executable, "-B", "-m", "unittest"], cwd=ws, capture_output=True, text=True)
    tests_changed = bool(git(ws, "status", "--porcelain", "--", "tests").strip())
    changed = [l[3:] for l in git(ws, "status", "--porcelain", "-uall").splitlines() if ".relay/" not in l]
    r.update({"condition": cond, "workspace": str(ws), "model": model, "effort": effort, "seconds": seconds,
              "exit_code": p.returncode, "all_tests_pass": check.returncode == 0, "tests_changed": tests_changed,
              "files_changed": changed, "stderr_tail": p.stderr[-500:] if p.returncode else ""})
    return r


def summary(results: list[dict]) -> str:
    rows = [("runs", lambda rs: str(len(rs))),
            ("all tests pass", lambda rs: f"{sum(r['all_tests_pass'] for r in rs)}/{len(rs)}")]
    for label, key in [("input tokens", lambda r: r["usage"]["input_tokens"]),
                       ("cached input", lambda r: r["usage"]["cached_input_tokens"]),
                       ("uncached input", lambda r: r["uncached_input_tokens"]),
                       ("output tokens", lambda r: r["usage"]["output_tokens"]),
                       ("shell commands", lambda r: r["commands"]),
                       ("command output bytes", lambda r: r["command_output_bytes"]),
                       ("test runs", lambda r: r["test_runs"]),
                       ("test output bytes", lambda r: r["test_output_bytes"]),
                       ("orchestrator tool calls", lambda r: len(r["mcp_calls"])),
                       ("seconds", lambda r: r["seconds"])]:
        rows.append((label, lambda rs, key=key: "{} ({})".format(
            round(statistics.median([key(r) for r in rs])), ", ".join(str(round(key(r))) for r in rs))))
    conds = sorted({r["condition"] for r in results}, key=lambda c: ("on", "off").index(c) if c in ("on", "off") else 9)
    by = {c: [r for r in results if r["condition"] == c] for c in conds}
    lines = ["| | " + " | ".join(f"plugin {c}: median (each run)" for c in conds) + " |",
             "|---" * (len(conds) + 1) + "|"]
    for label, fn in rows:
        lines.append(f"| {label} | " + " | ".join(fn(by[c]) for c in conds) + " |")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs-dir", required=True, type=Path)
    ap.add_argument("--fixture", type=Path, default=ROOT / "examples" / "bench-shipping")
    ap.add_argument("--conditions", default="on,off", help="Comma-separated, run in this order each round.")
    ap.add_argument("--repeat", type=int, default=1, help="Rounds of all conditions.")
    ap.add_argument("--model", default="gpt-6.2-sol")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--timeout", type=float, default=1200)
    ap.add_argument("--summary", action="store_true", help="Only print the table from results.jsonl.")
    a = ap.parse_args()
    a.runs_dir.mkdir(parents=True, exist_ok=True)
    results_path = a.runs_dir / "results.jsonl"
    if not a.summary:
        codex = codex_cli.resolve_command("auto")
        limits_before = codex_cli.read_rate_limits(codex)
        for _ in range(a.repeat):
            for cond in a.conditions.split(","):
                r = run_once(codex, a.fixture.resolve(), a.runs_dir, cond.strip(), a.model, a.effort, a.timeout)
                with results_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(r) + "\n")
                print(f"{cond}: pass={r['all_tests_pass']} input={r['usage']['input_tokens']} "
                      f"uncached={r['uncached_input_tokens']} output={r['usage']['output_tokens']} "
                      f"tests={r['test_runs']} ({r['test_output_bytes']} B) wrapper={r['wrapper_runs']} "
                      f"mcp={r['mcp_calls']} {r['seconds']} s", flush=True)
        limits_after = codex_cli.read_rate_limits(codex)
        print("plan usage (whole percentages, account-wide):",
              json.dumps({"before": limits_before.get("primary"), "after": limits_after.get("primary")}))
    results = [json.loads(l) for l in results_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for r in results:  # recount from the saved event stream, so parser fixes apply to earlier runs too
        ev = Path(r["workspace"] + ".events.jsonl")
        if ev.exists():
            r.update(parse_events(ev.read_text(encoding="utf-8").splitlines()))
    print(summary(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
