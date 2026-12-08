"""Optional Codex `PostModelRequest` hook: logs per-request token usage while an orchestrator task is active.

Codex runs it with the hook payload as JSON on stdin. It writes one line to
<cwd>/.relay/usage-hook.jsonl only when <cwd>/.relay/active exists, so threads that are not in
orchestrator mode are never logged. It prints nothing and always exits 0, so it cannot block Codex.
The payload's field names come from the Codex hooks documentation and are read defensively.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

KEEP = ("session_id", "turn_id", "model", "agent_id", "agent_type", "status", "hook_event_name")


def handle(payload: dict) -> Path | None:
    cwd = payload.get("cwd")
    if not cwd:
        return None
    relay = Path(cwd) / ".relay"
    active = relay / "active"
    if not active.is_file():
        return None
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "task_id": active.read_text(encoding="utf-8").strip()}
    entry.update({k: payload.get(k) for k in KEEP if k in payload})
    usage = payload.get("token_usage")
    if isinstance(usage, dict):
        entry["token_usage"] = {k: v for k, v in usage.items() if isinstance(v, (int, float))}
    out = relay / "usage-hook.jsonl"
    with out.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return out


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
