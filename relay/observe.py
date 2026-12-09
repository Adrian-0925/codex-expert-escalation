"""Lightweight, read-only observation of a Codex Desktop thread's consumption.

Source: the session log Codex itself writes for each local thread,
<CODEX_HOME>/sessions/YYYY/MM/DD/rollout-<time>-<thread id>.jsonl (seen in Codex Desktop
26.1201.5006.0, bundled codex 0.174.0-alpha.17). The file is only read; nothing in it is
changed, and account/user identifiers in it are never copied out.

Everything is computed by this program; no model is asked to judge anything. Four kinds of
figure are kept apart and never mixed:

  bytes             measured size of tool output text
  estimated tokens  bytes / 4, a rough guide only
  actual tokens     the per-request usage Codex logged for the model
  account quota     the plan's rate-limit percentages Codex logged (shared by everything on the
                    account in that window, so a delta is an upper bound for this thread)

Anything the log does not contain is reported as "unknown", not guessed.
"""

from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .config import codex_home

EST_BYTES_PER_TOKEN = 4
TOKEN_KEYS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens",
              "reasoning_output_tokens", "total_tokens")


def find_rollout(thread_id: str, home: Path | None = None, max_days: int = 14) -> Path | None:
    if not thread_id or not all(c.isalnum() or c == "-" for c in thread_id):
        return None
    root = (home or codex_home()) / "sessions"
    if not root.is_dir():
        return None
    days = sorted((p for p in root.glob("*/*/*") if p.is_dir()), reverse=True)[:max_days]
    for d in days:
        hits = list(d.glob(f"rollout-*-{thread_id}.jsonl"))
        if hits:
            return hits[0]
    hits = list(root.rglob(f"rollout-*-{thread_id}.jsonl"))
    return hits[0] if hits else None


def _ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        try:
            return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z").timestamp()
        except ValueError:
            return None


def _size(v) -> int:
    if v is None:
        return 0
    if not isinstance(v, str):
        v = json.dumps(v, ensure_ascii=False)
    return len(v.encode("utf-8"))


def _events(path: Path):
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def summarise_rollout(path: Path, since: str | None = None, until: str | None = None) -> dict:
    """Aggregate one thread's log, optionally limited to a time window (ISO timestamps)."""
    t_from, t_to = _ts(since), _ts(until)
    settings: list[dict] = []
    usage_by_model: dict[str, Counter] = defaultdict(Counter)
    requests = Counter()
    quota_first = quota_last = None
    tools = defaultdict(lambda: {"calls": 0, "output_bytes": 0, "failed": 0})
    commands = Counter()
    reads = Counter()
    big_outputs: list[tuple[int, str]] = []
    turns = {"completed": 0, "aborted": 0, "duration_ms": 0}
    compactions = 0
    calls_by_name = Counter()
    meta = {}
    for e in _events(path):
        typ = e.get("type")
        p = e.get("payload") or {}
        if typ == "session_meta":
            meta = {"cli_version": p.get("cli_version"), "originator": p.get("originator"),
                    "source": p.get("thread_source") or str(p.get("source")),
                    "parent_thread_id": p.get("parent_thread_id")}
            continue
        t = _ts(e.get("timestamp"))
        ptype = p.get("type")
        if t is not None and t_from and t < t_from:
            # Before the window: only remember the settings in force when the window opens.
            if ptype == "thread_settings_applied" or typ == "turn_context":
                ts = p.get("thread_settings") or p
                settings[:] = [{"at": e.get("timestamp"), "model": ts.get("model"),
                                "reasoning_effort": ts.get("reasoning_effort") or ts.get("effort"),
                                "service_tier": ts.get("service_tier"), "before_window": True}]
            continue
        if t is not None and t_to and t > t_to:
            continue
        if ptype == "thread_settings_applied":
            ts = p.get("thread_settings") or {}
            settings.append({"at": e.get("timestamp"), "model": ts.get("model"),
                             "reasoning_effort": ts.get("reasoning_effort"),
                             "service_tier": ts.get("service_tier")})
        elif typ == "turn_context":
            settings.append({"at": e.get("timestamp"), "model": p.get("model"),
                             "reasoning_effort": p.get("effort"), "service_tier": None})
        elif typ == "token_usage_record":
            model = p.get("model") or "unknown"
            requests[model] += 1
            for k in TOKEN_KEYS:
                v = (p.get("usage") or {}).get(k)
                if isinstance(v, (int, float)):
                    usage_by_model[model][k] += v
        elif ptype == "token_count":
            rl = p.get("rate_limits") or {}
            snap = {"at": e.get("timestamp"),
                    "primary_used_percent": (rl.get("primary") or {}).get("used_percent"),
                    "primary_window_minutes": (rl.get("primary") or {}).get("window_minutes"),
                    "secondary_used_percent": (rl.get("secondary") or {}).get("used_percent"),
                    "plan_type": rl.get("plan_type")}
            if snap["primary_used_percent"] is not None:
                quota_first = quota_first or snap
                quota_last = snap
        elif ptype == "item_completed":
            it = p.get("item") or {}
            kind = it.get("type")
            if kind == "CommandExecution":
                size = _size(it.get("aggregated_output"))
                name = "shell"
                tools[name]["calls"] += 1
                tools[name]["output_bytes"] += size
                if it.get("exit_code") not in (0, None):
                    tools[name]["failed"] += 1
                cmd = " ".join(it.get("command") or [])[-300:]
                commands[cmd] += 1
                for pc in it.get("parsed_cmd") or []:
                    if pc.get("type") == "read" and pc.get("path"):
                        reads[pc["path"]] += 1
                big_outputs.append((size, "shell: " + cmd[-120:]))
            elif kind == "McpToolCall":
                name = f"mcp:{it.get('server')}.{it.get('tool')}"
                size = _size(it.get("result"))
                tools[name]["calls"] += 1
                tools[name]["output_bytes"] += size
                if it.get("status") not in ("completed", None):
                    tools[name]["failed"] += 1
                big_outputs.append((size, name))
            elif kind in ("FileChange", "Extension"):
                name = kind if kind == "FileChange" else f"ext:{it.get('kind')}"
                tools[name]["calls"] += 1
                tools[name]["output_bytes"] += _size(it.get("results") if kind == "Extension" else None)
        elif ptype in ("function_call", "custom_tool_call") and typ == "response_item":
            calls_by_name[p.get("name") or "?"] += 1
        elif ptype == "task_complete":
            turns["completed"] += 1
            turns["duration_ms"] += p.get("duration_ms") or 0
        elif ptype == "turn_aborted":
            turns["aborted"] += 1
            turns["duration_ms"] += p.get("duration_ms") or 0
        elif typ == "compacted" or ptype == "compaction":
            compactions += 1
    total_bytes = sum(v["output_bytes"] for v in tools.values())
    repeated_cmds = {c: n for c, n in commands.items() if n > 1}
    repeated_reads = {r: n for r, n in reads.items() if n > 1}
    quota = None
    if quota_first and quota_last:
        quota = {"first": quota_first, "last": quota_last,
                 "primary_delta_percent": round(quota_last["primary_used_percent"]
                                                - quota_first["primary_used_percent"], 1),
                 "note": "account-wide; other threads, the auto-reviewer and expert runs in the same window "
                         "also count, so this is an upper bound for this thread"}
    return {
        "source_file": path.name,
        "session": meta,
        "window": {"since": since, "until": until},
        "settings_seen": _dedupe(settings),
        "requests": {"by_model": dict(requests), "total": sum(requests.values()),
                     "failed_or_retried": "unknown (not in the session log; needs the PostModelRequest hook)"},
        "actual_tokens": {m: dict(c) for m, c in usage_by_model.items()},
        "account_quota": quota or "unknown (no rate-limit snapshot in this window)",
        "tool_output": {
            "bytes": total_bytes,
            "estimated_tokens": total_bytes // EST_BYTES_PER_TOKEN,
            "estimate_note": f"bytes / {EST_BYTES_PER_TOKEN}; not a measured token count",
            "by_tool": {k: dict(v) for k, v in sorted(tools.items(), key=lambda kv: -kv[1]["output_bytes"])},
            "largest": [{"bytes": s, "what": w} for s, w in sorted(big_outputs, reverse=True)[:5]],
        },
        "repeats": {"same_command_run_again": repeated_cmds, "same_file_read_again": repeated_reads,
                    "note": "counted from identical command lines / read paths; a repeat can be legitimate "
                            "(rerunning tests after an edit)"},
        "model_tool_calls": dict(calls_by_name),
        "polls": {"wait_calls": calls_by_name.get("wait", 0),
                  "note": "each wait is a separate model request that re-sends the context"},
        "turns": {**turns, "note": "a turn still running when this was read is not counted yet"},
        "compactions": compactions,
    }


def _dedupe(settings: list[dict]) -> list[dict]:
    out, last = [], None
    for s in settings:
        key = (s["model"], s["reasoning_effort"], s["service_tier"] or (last or {}).get("service_tier"))
        if last is None or key != (last["model"], last["reasoning_effort"], last["service_tier"]):
            s = dict(s, service_tier=key[2])
            out.append(s)
            last = s
    return out


def subagents(thread_id: str, home: Path | None = None, since: str | None = None, max_days: int = 7) -> list[dict]:
    """Child sessions (for example the auto-review reviewer) whose log names this thread as parent."""
    root = (home or codex_home()) / "sessions"
    if not root.is_dir() or not thread_id:
        return []
    t_from = _ts(since)
    out = []
    days = sorted((p for p in root.glob("*/*/*") if p.is_dir()), reverse=True)[:max_days]
    for d in days:
        for f in d.glob("rollout-*.jsonl"):
            if t_from and os.path.getmtime(f) < t_from:
                continue
            try:
                with f.open(encoding="utf-8", errors="replace") as fh:
                    first = json.loads(fh.readline())
            except (OSError, json.JSONDecodeError):
                continue
            p = first.get("payload") or {}
            if first.get("type") == "session_meta" and p.get("parent_thread_id") == thread_id \
                    and p.get("id") != thread_id:
                s = summarise_rollout(f, since=since)
                out.append({"source": s["session"].get("source"), "file": f.name,
                            "requests": s["requests"]["total"], "actual_tokens": s["actual_tokens"]})
    return out


def expert_runs(ws: Path, task_id: str | None = None) -> dict:
    """Expert escalations recorded by this plugin (exact usage from the expert's own event stream)."""
    ledger = ws / ".relay" / "ledger.jsonl"
    runs, totals = 0, Counter()
    if ledger.is_file():
        for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("event") == "escalation_finished" and (task_id is None or ev.get("task_id") == task_id):
                runs += 1
                totals["seconds"] += ev.get("seconds") or 0
                for k, v in (ev.get("usage") or {}).items():
                    if isinstance(v, (int, float)):
                        totals[k] += v
    return {"runs": runs, **dict(totals)}


def observe(ws: Path, thread_id: str | None, since: str | None = None, task_id: str | None = None) -> dict:
    out = {"thread_id": thread_id, "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    path = find_rollout(thread_id) if thread_id else None
    if path is None:
        out["thread"] = ("unknown: no thread id from Codex" if not thread_id else
                         "unknown: no local session log for this thread (cloud-hosted threads keep none)")
    else:
        out["thread"] = summarise_rollout(path, since=since)
        out["subagents"] = subagents(thread_id, since=since) or []
        from .usage_hook import request_status  # late import: usage_hook imports _ts from here
        hooked = request_status(ws, thread_id, _ts(since))
        if hooked:
            out["thread"]["requests"]["failed_or_retried"] = hooked
    out["expert_runs"] = expert_runs(ws, task_id)
    out["run_wrapper"] = wrapper_savings(ws, task_id)
    return out


def wrapper_savings(ws: Path, task_id: str | None = None) -> dict:
    """Bytes the run wrapper kept out of the thread: raw log size vs what it printed."""
    d = ws / ".relay" / "runs"
    raw = shown = n = 0
    for p in d.glob("*/meta.json") if d.is_dir() else []:
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if task_id and m.get("task_id") != task_id:
            continue
        if isinstance(m.get("shown_bytes"), int):
            n += 1
            raw += m.get("raw_bytes") or 0
            shown += m["shown_bytes"]
    return {"runs": n, "raw_bytes": raw, "shown_bytes": shown,
            "note": "output bytes only; not tokens and not plan quota"}
