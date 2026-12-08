"""Is the expert actually stronger than the model this thread is running?

Escalating only makes sense upwards. If the user runs the Desktop thread on the
expert's model at the same or a higher effort (say gpt-6.2-astra / max while the
expert is gpt-6.2-astra / xhigh), handing work to the expert is a downgrade, so
orchestrator_escalate skips it and the thread keeps the work.

The thread's real model and effort come from Codex itself: first from the metadata
Codex attaches to every MCP tool call (`_meta["x-codex-turn-metadata"]`: `model`,
`reasoning_effort`), else from a read-only `thread/read` of the calling thread id in the
local store. Nothing is written. When neither says, the verdict is "unknown" and the
escalation is allowed (and the reply says why).
"""

from __future__ import annotations

import json
import os

from . import codex_cli

EFFORTS = ["minimal", "low", "medium", "high", "xhigh", "max", "ultra"]


def effort_rank(effort: str | None) -> int | None:
    if not effort:
        return None
    e = str(effort).strip().lower()
    return EFFORTS.index(e) if e in EFFORTS else None


def compare(thread_model: str | None, thread_effort: str | None,
            expert_model: str, expert_effort: str | None, model_order: list[str] | None = None) -> dict:
    """Return {"verdict": "stronger" | "not_stronger" | "unknown", "why": str}."""
    if not thread_model:
        return {"verdict": "unknown", "why": "the thread's model could not be read"}
    tm, em = thread_model.strip().lower(), expert_model.strip().lower()
    if tm == em:
        tr, er = effort_rank(thread_effort), effort_rank(expert_effort)
        if tr is None or er is None:
            return {"verdict": "unknown",
                    "why": f"same model {expert_model}, but effort {thread_effort!r} vs {expert_effort!r} is not comparable"}
        if er > tr:
            return {"verdict": "stronger", "why": f"same model, expert effort {expert_effort} > thread effort {thread_effort}"}
        return {"verdict": "not_stronger",
                "why": f"this thread already runs {thread_model} / {thread_effort}, the expert is "
                       f"{expert_model} / {expert_effort}: same model, no higher effort"}
    order = [m.strip().lower() for m in (model_order or [])]
    if tm in order and em in order:
        if order.index(em) > order.index(tm):
            return {"verdict": "stronger", "why": f"{expert_model} ranks above {thread_model} in roles.model_order"}
        return {"verdict": "not_stronger",
                "why": f"this thread runs {thread_model}, which ranks at or above the expert {expert_model} "
                       "in roles.model_order"}
    return {"verdict": "unknown",
            "why": f"{thread_model} vs {expert_model}: not both listed in roles.model_order"}


def thread_id_from_call(params: dict) -> str | None:
    """Best-effort thread id for an MCP tools/call: request _meta first, then the process env."""
    meta = params.get("_meta") if isinstance(params, dict) else None
    if isinstance(meta, dict):
        for holder in (meta, meta.get("x-codex-turn-metadata"), meta.get("codex")):
            if isinstance(holder, dict):
                for key in ("threadId", "thread_id", "codex_thread_id"):
                    if isinstance(holder.get(key), str) and holder[key]:
                        return holder[key]
    return os.environ.get("CODEX_THREAD_ID") or None


def _turn_metadata(params: dict) -> dict:
    """`_meta["x-codex-turn-metadata"]` of a tools/call (a dict, or a JSON string in some builds).

    Codex Desktop puts the turn's actual `model` and `reasoning_effort` there (seen with Codex
    Desktop 26.1201 / codex 0.174). This is the only source that also covers Desktop Work threads,
    which are not in the local thread store that `codex app-server` can list."""
    meta = params.get("_meta") if isinstance(params, dict) else None
    tm = meta.get("x-codex-turn-metadata") if isinstance(meta, dict) else None
    if isinstance(tm, str):
        try:
            tm = json.loads(tm)
        except ValueError:
            tm = None
    return tm if isinstance(tm, dict) else {}


def thread_from_call(params: dict) -> dict | None:
    """The calling turn's model/effort from the MCP request metadata, or None."""
    tm = _turn_metadata(params)
    model = tm.get("model")
    if not isinstance(model, str) or not model:
        return None
    effort = tm.get("reasoning_effort")
    return {"model": model, "reasoning_effort": effort if isinstance(effort, str) else None,
            "thread_id": thread_id_from_call(params), "source": "MCP call metadata (x-codex-turn-metadata)"}


def _pick(thread: dict, source: str) -> dict | None:
    model = thread.get("model")
    if not model:
        return None
    return {"model": model, "reasoning_effort": thread.get("reasoningEffort"),
            "thread_id": thread.get("id"), "source": source}


def detect(cmd: list[str], thread_id: str | None, timeout: float = 20) -> dict | None:
    """Read-only lookup of a locally stored thread (CLI/IDE threads). Desktop Work threads are
    not in the local store; for them the call metadata is used instead (thread_from_call)."""
    if not thread_id:
        return None
    with codex_cli.AppServer(cmd, timeout) as srv:
        return _pick(srv.request("thread/read", {"threadId": thread_id}).get("thread") or {}, "thread/read")


def check(cfg, workspace: str, roles: dict, thread_id: str | None = None,
          from_call: dict | None = None) -> dict:
    """Detect the thread and compare. Never raises: failures give verdict "unknown"."""
    if not cfg.expert.get("require_stronger_than_thread", True):
        return {"verdict": "unknown", "why": "check disabled (expert.require_stronger_than_thread = false)",
                "thread": None}
    thread = from_call
    if not thread:
        try:
            cmd = codex_cli.resolve_command(cfg.expert.get("codex_command", "auto"))
            thread = detect(cmd, thread_id, float(cfg.usage.get("rate_limit_timeout_sec", 20)))
        except Exception as exc:  # noqa: BLE001
            return {"verdict": "unknown", "why": f"could not read the thread's model: {exc}", "thread": None}
    if not thread:
        return {"verdict": "unknown", "why": "Codex did not report this thread's model", "thread": None}
    out = compare(thread["model"], thread.get("reasoning_effort"), roles["expert_model"],
                  roles.get("expert_reasoning_effort"), roles.get("model_order"))
    return {**out, "thread": thread}
