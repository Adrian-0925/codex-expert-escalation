"""Optional Codex `PostModelRequest` hook: logs per-request status and token usage.

Codex runs it with the hook payload as JSON on stdin. It writes one line to
<cwd>/.relay/usage-hook.jsonl only in projects that already use this plugin (a `.relay` folder
exists), tagged with the active task if there is one. Light-mode threads (no task) are logged
too, so failed or retried requests, which the session log does not keep, can be counted. The
file is rotated at 5 MB (one old copy kept). It prints nothing and always exits 0, so it cannot
block Codex. The payload's field names come from the Codex hooks documentation and are read
defensively.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

KEEP = ("session_id", "turn_id", "model", "agent_id", "agent_type", "status", "hook_event_name")
MAX_BYTES = 5 * 1024 * 1024
OK_STATUS = ("ok", "success", "succeeded", "completed", "complete")


def handle(payload: dict) -> Path | None:
    cwd = payload.get("cwd")
    if not cwd:
        return None
    relay = Path(cwd) / ".relay"
    if not relay.is_dir():
        return None
    active = relay / "active"
    task_id = active.read_text(encoding="utf-8").strip() if active.is_file() else None
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "task_id": task_id}
    entry.update({k: payload.get(k) for k in KEEP if k in payload})
    usage = payload.get("token_usage")
    if isinstance(usage, dict):
        entry["token_usage"] = {k: v for k, v in usage.items() if isinstance(v, (int, float))}
    out = relay / "usage-hook.jsonl"
    if out.is_file() and out.stat().st_size > MAX_BYTES:
        out.replace(out.with_name(out.name + ".1"))
    with out.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return out


def request_status(workspace: Path, thread_id: str, since_ts: float | None = None) -> dict | None:
    """Requests the hook logged for one thread (its session_id) since a time, counted by status.
    None when the hook has logged nothing for the thread."""
    from .observe import _ts  # late import: observe is heavier and only needed here
    by_status: dict[str, int] = {}
    for name in ("usage-hook.jsonl.1", "usage-hook.jsonl"):
        path = Path(workspace) / ".relay" / name
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("session_id") != thread_id:
                continue
            t = _ts(e.get("ts"))
            if since_ts and t is not None and t < since_ts:
                continue
            key = str(e.get("status") if e.get("status") is not None else "none")
            by_status[key] = by_status.get(key, 0) + 1
    if not by_status:
        return None
    total = sum(by_status.values())
    not_ok = sum(n for s, n in by_status.items() if s.lower() not in OK_STATUS)
    return {"source": "PostModelRequest hook", "requests_logged": total, "by_status": by_status,
            "not_ok": not_ok, "note": "status values as Codex sends them; 'not_ok' counts every status other "
                                      "than " + "/".join(OK_STATUS)}


def summarise(workspace: str, task_id: str) -> dict | None:
    """Sum logged usage for one task, split by model."""
    path = Path(workspace) / ".relay" / "usage-hook.jsonl"
    if not path.is_file():
        return None
    by_model: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("task_id") != task_id:
            continue
        key = f"{e.get('model') or '?'} ({e.get('agent_type') or 'root'})"
        agg = by_model.setdefault(key, {"requests": 0})
        agg["requests"] += 1
        for k, v in (e.get("token_usage") or {}).items():
            agg[k] = agg.get(k, 0) + v
    return by_model or None


def main() -> None:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace") or "{}")
        if isinstance(payload, dict):
            handle(payload)
    except Exception:  # noqa: BLE001  never break the Codex turn
        pass
    sys.exit(0)
