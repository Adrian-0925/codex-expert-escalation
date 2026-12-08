"""Measure what model switching costs, from local Codex session logs and orchestrator ledgers (read-only).

    python -X utf8 scripts/routing_cost.py [--workspace D:\\project ...] [--json]

Part 1, switching inside one thread (option A, "change the model per phase in a long session"):
for every pair of consecutive model requests in every local thread, note whether the model or
reasoning effort changed in between and how long the gap was, and compare the second request's
prompt-cache hit. Switches are compared with no-switch pairs of a similar gap, so a cache that
simply expired is not blamed on the switch.

Part 2, a stable main thread plus a local expert (option B, what this plugin does): for every
escalation in the given workspaces' ledgers, the expert's own tokens and time, the hand-off file
size, the hand-back size, the expert's file reads, and what the executor thread itself spent
while it waited.

Prints aggregate numbers only (no prompts, code or identifiers).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import observe  # noqa: E402
from relay.config import codex_home  # noqa: E402

STATIC_PREFIX_GUESS = 16000  # cached tokens seen right after a switch: the shared static prefix


def _t(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def thread_pairs(path: Path) -> list[dict]:
    pairs, setting, changed, prev = [], None, False, None
    for e in observe._events(path):
        p = e.get("payload") or {}
        if e.get("type") == "turn_context" or p.get("type") == "thread_settings_applied":
            ts = p.get("thread_settings") or p
            key = (ts.get("model"), ts.get("reasoning_effort") or ts.get("effort"))
            if key[0]:
                if setting is not None and key != setting:
                    changed = True
                setting = key
        elif e.get("type") == "token_usage_record":
            u = p.get("usage") or {}
            cur = {"t": _t(e["timestamp"]), "input": u.get("input_tokens") or 0,
                   "cached": u.get("cached_input_tokens") or 0}
            if prev is not None and cur["input"]:
                pairs.append({"t": cur["t"], "switch": changed, "gap": cur["t"] - prev["t"], "input": cur["input"],
                              "cached": cur["cached"], "prev_input": prev["input"]})
            changed = False
            prev = cur
    return pairs


def part1(days: int) -> dict:
    root = codex_home() / "sessions"
    cutoff = datetime.now().timestamp() - days * 86400
    pairs = []
    for f in root.rglob("rollout-*.jsonl"):
        if f.stat().st_mtime >= cutoff:
            pairs += thread_pairs(f)

    def bucket(sel):
        if not sel:
            return {"pairs": 0}
        ratios = [p["cached"] / p["input"] for p in sel]
        uncached = [p["input"] - p["cached"] for p in sel]
        return {"pairs": len(sel), "median_cache_hit": round(statistics.median(ratios), 3),
                "median_uncached_tokens": int(statistics.median(uncached)),
                "median_context_tokens": int(statistics.median(p["input"] for p in sel))}

    short = lambda p: p["gap"] <= 300
    return {
        "switch_gap_le_5min": bucket([p for p in pairs if p["switch"] and short(p)]),
        "switch_gap_gt_5min": bucket([p for p in pairs if p["switch"] and not short(p)]),
        "no_switch_gap_le_5min": bucket([p for p in pairs if not p["switch"] and short(p)]),
        "no_switch_gap_5_to_60min": bucket([p for p in pairs if not p["switch"] and 300 < p["gap"] <= 3600]),
        "no_switch_gap_gt_60min": bucket([p for p in pairs if not p["switch"] and p["gap"] > 3600]),
    }


def part2(workspaces: list[Path]) -> list[dict]:
    out = []
    for ws in workspaces:
        ledger = ws / ".relay" / "ledger.jsonl"
        if not ledger.is_file():
            continue
        started = {}
        for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            key = (ev.get("task_id"), ev.get("escalation"))
            if ev.get("event") == "escalation_started":
                started[key] = ev
            elif ev.get("event") == "escalation_finished" and key in started:
                tdir = ws / ".relay" / "tasks" / ev["task_id"]
                handoff = tdir / "handoffs" / f"{ev['escalation']}-handoff.md"
                events = tdir / "experts" / f"{ev['escalation']}-events.jsonl"
                reads = cmds = 0
                if events.is_file():
                    for l in events.read_text(encoding="utf-8", errors="replace").splitlines():
                        try:
                            it = (json.loads(l).get("item") or {})
                        except json.JSONDecodeError:
                            continue
                        if it.get("type") == "command_execution" and json.loads(l).get("type") == "item.completed":
                            cmds += 1
                            if any(w in (it.get("command") or "") for w in ("Get-Content", "cat ", "type ", "sed -n")):
                                reads += 1
                state = json.loads((tdir / "state.json").read_text(encoding="utf-8"))
                u = ev.get("usage") or {}
                out.append({"workspace": ws.name, "escalation": ev["escalation"], "reason": started[key].get("reason"),
                            "expert_seconds": ev.get("seconds"), "expert_input": u.get("input_tokens"),
                            "expert_cached": u.get("cached_input_tokens"), "expert_output": u.get("output_tokens"),
                            "expert_reasoning": u.get("reasoning_output_tokens"),
                            "handoff_bytes": handoff.stat().st_size if handoff.is_file() else None,
                            "expert_commands": cmds, "expert_file_reads": reads,
                            "started_at": started[key]["ts"], "task_created": state["created_at"]})
    return out


def executor_side(esc: dict, thread_ids: list[str]) -> dict | None:
    """Executor thread's spend while the expert ran, and its context size just before."""
    start = esc["started_at"][:-2] + ":" + esc["started_at"][-2:]
    end_t = _t(start) + float(esc["expert_seconds"] or 0)
    end = datetime.fromtimestamp(end_t).astimezone().isoformat()
    for tid in thread_ids:
        f = observe.find_rollout(tid)
        if f is None:
            continue
        before = [p for p in thread_pairs(f) if p["t"] < _t(start)]
        w = observe.summarise_rollout(f, since=start, until=end)
        if not w["requests"]["total"]:
            continue
        tok = next(iter(w["actual_tokens"].values()), {})
        return {"thread_requests_while_waiting": w["requests"]["total"], "wait_polls": w["polls"]["wait_calls"],
                "thread_input_while_waiting": tok.get("input_tokens"), "thread_cached_while_waiting":
                tok.get("cached_input_tokens"), "thread_output_while_waiting": tok.get("output_tokens"),
                "thread_context_at_escalation": before[-1]["input"] if before else None}
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", action="append", default=[])
    ap.add_argument("--thread", action="append", default=[], help="thread ids to look up the executor side")
    ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args()
    res = {"part1_switch_in_thread": part1(a.days), "part2_local_expert": []}
    for esc in part2([Path(w) for w in a.workspace]):
        esc["executor"] = executor_side(esc, a.thread) if a.thread else None
        res["part2_local_expert"].append(esc)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
