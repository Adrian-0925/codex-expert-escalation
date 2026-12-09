"""Side-by-side consumption of two or more Codex Desktop threads, from their local session logs (read-only).

    python -X utf8 scripts/compare_threads.py <thread id> <thread id> [...]

For each thread: settings, model requests, actual tokens, account quota change, turn duration,
all tool output bytes, test runs (commands that run `unittest`, directly or through the run
wrapper) with their output bytes, file edits, failed commands, orchestrator tool calls,
`wait` polls, and child sessions such as the auto-reviewer. Prints numbers only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import observe  # noqa: E402


def extra(path: Path) -> dict:
    test_runs, test_bytes, edits, failed = 0, 0, 0, 0
    for e in observe._events(path):
        it = (e.get("payload") or {}).get("item") or {}
        if (e.get("payload") or {}).get("type") != "item_completed":
            continue
        if it.get("type") == "CommandExecution":
            cmd = " ".join(it.get("command") or [])
            if it.get("exit_code") not in (0, None):
                failed += 1
            if "unittest" in cmd:
                test_runs += 1
                test_bytes += observe._size(it.get("aggregated_output"))
        elif it.get("type") == "FileChange":
            edits += len(it.get("changes") or {})
    return {"test_runs": test_runs, "test_output_bytes": test_bytes, "files_edited": edits,
            "commands_nonzero_exit": failed}


def one(tid: str) -> dict:
    f = observe.find_rollout(tid)
    if f is None:
        return {"thread": tid, "error": "no local session log"}
    s = observe.summarise_rollout(f)
    tok = {}
    for u in s["actual_tokens"].values():
        for k, v in u.items():
            tok[k] = tok.get(k, 0) + v
    q = s["account_quota"]
    return {
        "thread": tid[:8],
        "settings": [(x["model"], x["reasoning_effort"], x["service_tier"]) for x in s["settings_seen"]],
        "requests": s["requests"]["total"],
        "input_tokens": tok.get("input_tokens", 0),
        "cached_input_tokens": tok.get("cached_input_tokens", 0),
        "uncached_input_tokens": tok.get("input_tokens", 0) - tok.get("cached_input_tokens", 0),
        "output_tokens": tok.get("output_tokens", 0),
        "reasoning_tokens": tok.get("reasoning_output_tokens", 0),
        "quota_5h_percent": (q["first"]["primary_used_percent"], q["last"]["primary_used_percent"])
        if isinstance(q, dict) else q,
        "turn_seconds": round(s["turns"]["duration_ms"] / 1000, 1),
        "turns_completed": s["turns"]["completed"],
        "tool_output_bytes": s["tool_output"]["bytes"],
        "orchestrator_calls": sum(v["calls"] for k, v in s["tool_output"]["by_tool"].items()
                                  if k.startswith("mcp:orchestrator.")),
        "orchestrator_output_bytes": sum(v["output_bytes"] for k, v in s["tool_output"]["by_tool"].items()
                                         if k.startswith("mcp:orchestrator.")),
        "wait_polls": s["polls"]["wait_calls"],
        "child_sessions": len(observe.subagents(tid)),
        **extra(f),
    }


def main() -> int:
    rows = [one(t) for t in sys.argv[1:]]
    keys = [k for k in rows[0] if k != "thread"] if rows else []
    width = max(len(k) for k in keys) if keys else 10
    print(f"{'':{width}}  " + "  ".join(f"{r['thread']:>22}" for r in rows))
    for k in keys:
        print(f"{k:{width}}  " + "  ".join(f"{str(r.get(k)):>22}" for r in rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
