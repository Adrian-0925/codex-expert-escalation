"""Tool handlers: the orchestration rules live here."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from . import codex_cli, expert, handoff, strength, usage_hook
from . import config as cfgmod
from . import workspace as wsmod
from .state import Store, now, workspace_lock

_running: set[str] = set()  # "<workspace>|<escalation id>" currently executing in this process
_running_guard = threading.Lock()

REASONS = ["repeated_failure", "wrong_assumption", "design_decision", "hard_subproblem", "explicit_request"]
DELIVERABLES = ["patch", "decision", "diagnosis"]
ESCALATION_MODES = ("eager", "balanced")

# Seen in Desktop: with only "escalate when you would be guessing", a capable executor did a
# hard Unicode-width step itself and never escalated. Eager mode makes the hand-off the default
# for hard parts instead of a last resort.
EAGER_GUIDE = (
    "Escalation mode is eager: the user wants the expert used for the hard parts. Before you write "
    "code for a step, check whether it has a hard part: a subtle algorithm or tricky edge cases (text "
    "and Unicode, dates and time zones, floating point, parsing), concurrency or races, security or "
    "auth, data formats or public APIs others depend on, performance, an unfamiliar library or "
    "protocol, or a choice between approaches the user did not settle. If it does, or you are unsure, "
    "do not try it first: escalate the hard part now (reason hard_subproblem or design_decision, "
    "deliverable patch for code, decision for a choice). Escalate only the hard core, never the whole "
    "feature: split it into its own plan step, ask for the smallest piece that holds the difficulty "
    "(for example one helper with a given signature, or a decision), and list in `notes` the parts you "
    "will write yourself. You keep the easy parts: plain loops and glue code, parameters, I/O, "
    "formatting, error messages, tests and verification. Escalations left for this task: {left}."
)


def _escalation_mode(cfg, state: dict | None = None) -> str:
    mode = (state or {}).get("escalation_mode") or cfg.expert.get("escalation_mode", "eager")
    return mode if mode in ESCALATION_MODES else "eager"


class ToolError(Exception):
    pass


# --------------------------------------------------------------------------- helpers

def _ctx(args: dict):
    ws = args.get("workspace")
    if not ws:
        raise ToolError("workspace (absolute path of the project root) is required")
    ws = os.path.abspath(ws)
    store = Store(ws)
    cfg = cfgmod.load(ws)
    return ws, store, cfg


def _active(store: Store) -> dict:
    tid = store.active_task_id()
    if not tid:
        raise ToolError("no active orchestrator task in this workspace; call orchestrator_start first")
    return store.load(tid)


def _budget_left(state: dict) -> int:
    used = sum(1 for e in state["escalations"] if e.get("counts_against_budget"))
    return int(state["budget"]["max_escalations_per_task"]) - used


def _codex(cfg) -> list[str]:
    return codex_cli.resolve_command(cfg.expert.get("codex_command", "auto"))


def _rate_limits(cfg) -> dict | None:
    if not cfg.usage.get("read_rate_limits", True):
        return None
    try:
        return codex_cli.read_rate_limits(_codex(cfg), float(cfg.usage.get("rate_limit_timeout_sec", 20)))
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def _quota_blocked(rl: dict | None) -> bool:
    if not rl or "error" in rl:
        return False
    return rl.get("ordinary_usage_allowed") is False or bool(rl.get("limit_reached"))


def _expert_check(cfg, ws: str, roles: dict, args: dict) -> dict:
    """Is the expert stronger than what this Desktop thread runs? (see relay/strength.py)"""
    return strength.check(cfg, ws, roles, args.get("_thread_id"), args.get("_thread_from_call"))


# Seen in Desktop: after a skip, the thread spawned its own sub-agent as a stand-in "expert".
NO_WORKAROUND = ("Do not work around this: do not spawn a sub-agent, start another model or session, or run "
                 "`codex exec` to act as the expert. This thread is already at least as strong as the expert, "
                 "so it does the step itself.")


def _thread_label(chk: dict) -> str:
    t = chk.get("thread") or {}
    return " / ".join(x for x in (t.get("model"), t.get("reasoning_effort")) if x) or "a model"


def _key(ws: str, esc_id: str) -> str:
    return os.path.normcase(ws) + "|" + esc_id


def _clear_stale_in_flight(store: Store, state: dict) -> str | None:
    """An escalation recorded as in flight but not running in this process was interrupted."""
    esc_id = state.get("in_flight")
    if not esc_id:
        return None
    with _running_guard:
        if _key(str(store.workspace), esc_id) in _running:
            return None
    for e in state["escalations"]:
        if e["id"] == esc_id and e.get("status") in ("running", "approved"):
            if e.get("backend") == "native" and e.get("status") == "approved":
                return None  # native expert runs in the Desktop thread; wait for orchestrator_handback
            e["status"] = "interrupted"
            e["ended_at"] = now()
    state["in_flight"] = None
    store.save(state)
    store.ledger({"event": "escalation_interrupted", "task_id": state["task_id"], "escalation": esc_id})
    return esc_id


def _step(state: dict, name: str) -> dict:
    return state["steps"].setdefault(name or "-", {
        "failed_verifications": 0, "failed_since_escalation": 0, "escalations": 0,
        "done": False, "last_outcome": None,
    })


def _summary(state: dict, records: int = 8) -> dict:
    escs = []
    for e in state["escalations"]:
        escs.append({
            "id": e["id"], "reason": e["reason"], "step": e.get("step"), "backend": e.get("backend"),
            "status": e.get("status"), "expert_status": (e.get("result") or {}).get("status"),
            "summary": (e.get("result") or {}).get("summary"),
            "handback": (e.get("result") or {}).get("handback"),
            "usage": e.get("usage"), "seconds": e.get("seconds"),
            "handoff_path": e.get("handoff_path"),
        })
    return {
        "task_id": state["task_id"], "status": state["status"], "goal": state["goal"],
        "acceptance_criteria": state["acceptance_criteria"], "constraints": state["constraints"],
        "plan": state["plan"], "steps": state["steps"],
        "recent_records": state["records"][-records:],
        "escalations": escs, "escalations_remaining": _budget_left(state),
        "in_flight": state.get("in_flight"), "roles": state["roles"],
        "task_dir": str(Path(state["workspace"]) / ".relay" / "tasks" / state["task_id"]),
    }


# --------------------------------------------------------------------------- tools

def orchestrator_start(args: dict) -> dict:
    ws, store, cfg = _ctx(args)
    with workspace_lock(ws):
        active = store.active_task_id()
        if active and not args.get("force_new"):
            state = store.load(active)
            interrupted = _clear_stale_in_flight(store, state)
            out = {"resumed": True, **_summary(state)}
            if interrupted:
                out["warning"] = (f"Escalation {interrupted} was interrupted before it returned. The expert may have "
                                  "left partial edits: inspect `git status`/`git diff` before continuing.")
            out["next"] = "Resumed the existing task. Continue from its plan and records; do not restart finished steps."
            chk = _expert_check(cfg, ws, state["roles"], args)
            out["expert_check"] = chk
            out["escalation_mode"] = mode = _escalation_mode(cfg, state)
            if chk["verdict"] == "not_stronger":
                out["next"] += (" Note: " + chk["why"] + ". Escalating would be a downgrade, so orchestrator_escalate "
                                "will skip it; do the hard parts yourself. " + NO_WORKAROUND)
            elif mode == "eager" and _budget_left(state) > 0:
                out["next"] += " " + EAGER_GUIDE.format(left=_budget_left(state))
            return out
        if active:
            old = store.load(active)
            old["status"] = "superseded"
            store.save(old)
            store.ledger({"event": "task_superseded", "task_id": active})
        goal = (args.get("goal") or "").strip()
        acc = [a for a in (args.get("acceptance_criteria") or []) if str(a).strip()]
        if not goal or not acc:
            raise ToolError("goal and at least one acceptance criterion are required")
        store.ensure_gitignore()
        tid = store.new_task_id()
        rl = _rate_limits(cfg)
        state = {
            "task_id": tid, "created_at": now(), "updated_at": now(), "status": "active",
            "workspace": ws, "goal": goal, "acceptance_criteria": acc,
            "constraints": list(args.get("constraints") or []), "plan": list(args.get("plan") or []),
            "roles": dict(cfg.roles), "budget": dict(cfg.budget), "backend": cfg.expert["backend"],
            "escalation_mode": _escalation_mode(cfg), "config_source": cfg.source,
            "steps": {}, "records": [], "escalations": [], "in_flight": None,
            "rate_limits_at_start": rl, "rate_limits_at_finish": None,
            "expert_usage_totals": {"runs": 0, "seconds": 0.0, "input_tokens": 0, "cached_input_tokens": 0,
                                    "output_tokens": 0, "reasoning_output_tokens": 0},
        }
        store.save(state)
        store.set_active(tid)
        store.ledger({"event": "task_started", "task_id": tid, "roles": cfg.roles, "backend": cfg.expert["backend"]})
        out = {"resumed": False, **_summary(state), "budget": state["budget"], "backend": state["backend"],
               "escalation_mode": state["escalation_mode"], "rate_limits": rl}
        out["next"] = (f"Task started. This thread is the executor; it should be running "
                       f"{cfg.roles['executor_model']} (set in the Desktop model picker). Work the plan yourself. "
                       "Record each verification with orchestrator_record.")
        chk = _expert_check(cfg, ws, state["roles"], args)
        out["expert_check"] = chk
        if chk["verdict"] == "not_stronger":
            out["next"] += (" Note: " + chk["why"] + ". Escalating would be a downgrade, so orchestrator_escalate "
                            "will skip it; do the hard parts yourself. " + NO_WORKAROUND)
        elif state["escalation_mode"] == "eager" and _budget_left(state) > 0:
            out["next"] += " " + EAGER_GUIDE.format(left=_budget_left(state))
        else:
            out["next"] += " Escalate only per the rules."
        if _quota_blocked(rl):
            out["warning"] = "The ChatGPT plan reports its Codex rate limit as reached; expert runs will be refused until it resets."
        return out


def orchestrator_record(args: dict) -> dict:
    ws, store, cfg = _ctx(args)
    kind = args.get("kind")
    outcome = args.get("outcome", "info")
    if kind not in ("attempt", "verification", "note", "step_done"):
        raise ToolError("kind must be one of attempt, verification, note, step_done")
    if outcome not in ("pass", "fail", "info"):
        raise ToolError("outcome must be pass, fail or info")
    with workspace_lock(ws):
        state = _active(store)
        b = state["budget"]
        max_ev = int(cfg.context.get("max_evidence_chars", 4000))
        ev = str(args.get("evidence") or "")
        if len(ev) > max_ev:
            ev = ev[:max_ev // 2] + "\n...[middle truncated]...\n" + ev[-max_ev // 2:]
        rec = {"seq": len(state["records"]) + 1, "ts": now(), "step": args.get("step") or "-", "kind": kind,
               "outcome": outcome, "summary": str(args.get("summary") or "")[:1000],
               "command": str(args.get("command") or "")[:500], "evidence": ev}
        state["records"].append(rec)
        st = _step(state, rec["step"])
        st["last_outcome"] = outcome
        if kind == "verification" and outcome == "fail":
            st["failed_verifications"] += 1
            st["failed_since_escalation"] += 1
        elif kind == "verification" and outcome == "pass":
            st["failed_since_escalation"] = 0
        elif kind == "step_done":
            st["done"] = True
        left = _budget_left(state)
        limit = int(b["max_failed_verifications_per_step"])
        eager = _escalation_mode(cfg, state) == "eager"
        if len(state["records"]) >= int(b["max_records_per_task"]):
            action, advice = "stop_and_report", "Record limit reached for this task: stop and report progress to the user."
        elif eager and 0 < st["failed_since_escalation"] < limit and left > 0:
            action = "escalate"
            advice = (f"Step '{rec['step']}' failed verification (escalation mode: eager). If the output shows an "
                      "obvious slip you can see the fix for (typo, missing import, wrong path), fix it and rerun. "
                      "Otherwise do not try another approach yourself: call orchestrator_escalate now with "
                      "reason=repeated_failure (or wrong_assumption), the failing command and its output.")
        elif st["failed_since_escalation"] >= limit:
            if left > 0:
                action = "escalate"
                advice = (f"Step '{rec['step']}' has failed verification {st['failed_since_escalation']} times. "
                          "Do not try another approach yourself: call orchestrator_escalate with reason=repeated_failure.")
                if st["escalations"]:
                    advice += " This step was already escalated once; include what changed since then."
            else:
                action = "stop_and_report"
                advice = "Escalation budget is used up and this step keeps failing: stop and report to the user."
        elif kind == "verification" and outcome == "fail":
            action, advice = "continue", "First failure on this step is yours to fix. A second failure means escalate."
        else:
            action, advice = "continue", "Continue."
        store.save(state)
        return {"seq": rec["seq"], "step": rec["step"], "step_stats": st, "action": action, "advice": advice,
                "escalations_remaining": left}


def _validate_escalation(args: dict) -> dict:
    reason = args.get("reason")
    if reason not in REASONS:
        raise ToolError(f"reason must be one of {REASONS}")
    deliverable = args.get("deliverable", "patch")
    if deliverable not in DELIVERABLES:
        raise ToolError(f"deliverable must be one of {DELIVERABLES}")
    question = (args.get("question") or "").strip()
    if len(question) < 20:
        raise ToolError("question must state the specific sub-problem (at least 20 characters)")
    return {"reason": reason, "deliverable": deliverable, "question": question,
            "step": args.get("step") or "-",
            "completed": list(args.get("completed") or []),
            "failed_attempts": list(args.get("failed_attempts") or []),
            "blockers": str(args.get("blockers") or ""),
            "relevant_files": list(args.get("relevant_files") or []),
            "verification_commands": list(args.get("verification_commands") or []),
            "notes": str(args.get("notes") or "")}


def orchestrator_escalate(args: dict) -> dict:
    if os.environ.get("RELAY_ROLE") == "expert":
        raise ToolError("refused: the expert cannot escalate (no recursive escalation)")
    ws, store, cfg = _ctx(args)
    req = _validate_escalation(args)
    with workspace_lock(ws):
        state = _active(store)
        _clear_stale_in_flight(store, state)
        if state.get("in_flight"):
            return {"status": "refused", "reason": f"escalation {state['in_flight']} is still in flight",
                    "action": "wait_or_handback"}
        left = _budget_left(state)
        if left <= 0:
            store.ledger({"event": "escalation_refused_budget", "task_id": state["task_id"]})
            return {"status": "refused", "reason": "escalation budget for this task is used up",
                    "action": "stop_and_report",
                    "advice": "Do not loop. Finish what is verifiable, then report the blocker to the user."}
        roles = state["roles"]
        if (roles["expert_model"] == roles["executor_model"]
                and roles.get("expert_reasoning_effort") == roles.get("executor_reasoning_effort")):
            return {"status": "single_model", "action": "continue_yourself",
                    "advice": "executor and expert roles map to the same model and effort; there is no stronger "
                              "model to hand off to, so continue the work yourself."}
        chk = _expert_check(cfg, ws, roles, args)
        if chk["verdict"] == "not_stronger":
            store.ledger({"event": "escalation_skipped_not_stronger", "task_id": state["task_id"],
                          "thread": chk.get("thread"), "expert_model": roles["expert_model"],
                          "expert_reasoning_effort": roles.get("expert_reasoning_effort")})
            return {"status": "skipped_not_stronger", "action": "continue_yourself", "expert_check": chk,
                    "advice": chk["why"] + ". Handing off would not be an upgrade, so no expert was started and no "
                              "budget was used. Continue this step yourself. " + NO_WORKAROUND,
                    "tell_user": ("This thread already runs " + _thread_label(chk) + ", which is at least as strong as "
                                  "the expert, so I am doing this step myself instead of handing it off.")}
        esc_id = f"E{len(state['escalations']) + 1}"
        task_dir = store.task_dir(state["task_id"])
        esc = {"id": esc_id, "started_at": now(), "backend": cfg.expert["backend"],
               "expert_model": roles["expert_model"], "expert_reasoning_effort": roles["expert_reasoning_effort"],
               "counts_against_budget": False, "status": "preparing", **req}
        state["escalations"].append(esc)
        handoff_text = handoff.render(state, esc, cfg)
        handoff_path = task_dir / "handoffs" / f"{esc_id}-handoff.md"
        handoff_path.parent.mkdir(parents=True, exist_ok=True)
        handoff_path.write_text(handoff_text, encoding="utf-8")
        esc["handoff_path"] = str(handoff_path)
        esc["fingerprint_before"] = wsmod.fingerprint(Path(ws), req["relevant_files"])
        rl_before = _rate_limits(cfg)
        esc["rate_limits_before"] = rl_before
        if _quota_blocked(rl_before):
            esc["status"] = "skipped_quota"
            esc["ended_at"] = now()
            store.save(state)
            store.ledger({"event": "escalation_skipped_quota", "task_id": state["task_id"], "escalation": esc_id})
            return {"status": "skipped_quota", "escalation_id": esc_id, "rate_limits": rl_before,
                    "action": "continue_yourself_or_stop",
                    "advice": "The plan's Codex rate limit is reached, so no expert was started and no budget was "
                              "used. Continue alone if the step is tractable; otherwise stop and tell the user. "
                              f"The handoff is saved at {handoff_path} for a later retry."}

        if cfg.expert["backend"] == "native":
            esc["status"] = "approved"
            esc["counts_against_budget"] = True
            state["in_flight"] = esc_id
            store.save(state)
            store.ledger({"event": "escalation_approved_native", "task_id": state["task_id"], "escalation": esc_id,
                          "reason": req["reason"]})
            return {
                "status": "approved", "backend": "native", "escalation_id": esc_id,
                "handoff_path": str(handoff_path),
                "spawn": {"agent_type": cfg.expert.get("native_agent_type", "orchestrator_expert"), "fork_turns": "none",
                          "message": f"Read the handoff file {handoff_path} and follow it exactly. "
                                     "Return only the JSON object it asks for."},
                "action": "spawn_expert_then_handback",
                "advice": "Spawn the expert with exactly these spawn settings, then wait for it. Do not edit files "
                          "while it runs. When it finishes, call orchestrator_handback with its JSON result.",
            }

        # backend == exec: run the expert now; this thread waits, so there is one writer at a time.
        esc["status"] = "running"
        esc["counts_against_budget"] = True
        state["in_flight"] = esc_id
        store.save(state)
        store.ledger({"event": "escalation_started", "task_id": state["task_id"], "escalation": esc_id,
                      "reason": req["reason"], "step": req["step"], "expert_model": roles["expert_model"]})
        key = _key(ws, esc_id)
        with _running_guard:
            _running.add(key)
    # Run outside the lock so orchestrator_status stays answerable during the run.
    try:
        codex = _codex(cfg)
        run = expert.run(codex, cfg, ws, handoff_text, req["deliverable"], task_dir / "experts", esc_id)
        run["codex_version"] = codex_cli.version(codex)
    except Exception as exc:  # noqa: BLE001
        run = {"exit_code": None, "timed_out": False, "seconds": 0, "usage": None, "result": None,
               "errors": [f"{type(exc).__name__}: {exc}"]}
    finally:
        with _running_guard:
            _running.discard(key)
    rl_after = _rate_limits(cfg)
    with workspace_lock(ws):
        state = store.load(state["task_id"])
        esc = next(e for e in state["escalations"] if e["id"] == esc_id)
        return _complete_escalation(store, state, esc, run.get("result"), run, rl_after, ws)


def _complete_escalation(store, state, esc, result, run: dict, rl_after, ws) -> dict:
    after = wsmod.fingerprint(Path(ws), esc.get("relevant_files"))
    changed = wsmod.diff_between(esc.get("fingerprint_before") or {}, after)
    if result is None:
        status = "timed_out" if run.get("timed_out") else "failed"
    else:
        status = "completed"
    esc.update({"status": status, "ended_at": now(), "result": result, "usage": run.get("usage"),
                "seconds": run.get("seconds"), "exit_code": run.get("exit_code"),
                "errors": run.get("errors"), "files_changed_in_workspace": changed,
                "rate_limits_after": rl_after, "codex_version": run.get("codex_version"),
                "expert_thread_id": run.get("thread_id"), "events_path": run.get("events_path"),
                "command": run.get("command")})
    tot = state["expert_usage_totals"]
    if run.get("seconds"):
        tot["runs"] += 1
        tot["seconds"] = round(tot["seconds"] + float(run["seconds"]), 1)
    for k, v in (run.get("usage") or {}).items():
        if isinstance(v, int):
            tot[k] = tot.get(k, 0) + v
    st = _step(state, esc.get("step"))
    st["escalations"] += 1
    st["failed_since_escalation"] = 0
    state["in_flight"] = None
    store.save(state)
    store.ledger({"event": "escalation_finished", "task_id": state["task_id"], "escalation": esc["id"],
                  "status": status, "expert_status": (result or {}).get("status"), "usage": run.get("usage"),
                  "seconds": run.get("seconds"), "files_changed": changed})
    out = {"status": status, "escalation_id": esc["id"], "expert_result": result,
           "files_changed_in_workspace": changed, "usage": run.get("usage"), "seconds": run.get("seconds"),
           "rate_limits_before": esc.get("rate_limits_before"), "rate_limits_after": rl_after,
           "handoff_path": esc.get("handoff_path"), "escalations_remaining": _budget_left(state)}
    if result is None:
        out["errors"] = run.get("errors")
        out["raw_final_message"] = run.get("raw_final_message")
        out["stderr_tail"] = run.get("stderr_tail")
        out["action"] = "inspect_then_decide"
        out["advice"] = ("The expert did not return a usable result. Check `git status`/`git diff` for partial edits. "
                         "Do not re-escalate the same question unchanged; continue if you can, otherwise report.")
    elif result.get("status") == "blocked":
        out["action"] = "stop_and_report"
        out["advice"] = "The expert reports the problem needs the user. Stop and relay open_questions to the user."
    else:
        out["action"] = "continue_from_handback"
        out["advice"] = ("You are the executor again. Do not redo the expert's work. Run handback.verify_commands, "
                         "record them with orchestrator_record, then follow handback.next_steps. If any handback.replan_if "
                         "sign appears, escalate (if budget remains) instead of improvising.")
    return out


def orchestrator_handback(args: dict) -> dict:
    """Native backend: record the result the Desktop-spawned expert returned."""
    ws, store, cfg = _ctx(args)
    esc_id = args.get("escalation_id")
    raw = args.get("expert_result")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = {"status": "partial", "summary": raw[:4000], "root_cause": "", "decisions": [],
                   "files_changed": [], "verification": [],
                   "handback": {"next_steps": [], "verify_commands": [], "replan_if": []}, "open_questions": []}
    with workspace_lock(ws):
        state = _active(store)
        esc = next((e for e in state["escalations"] if e["id"] == esc_id), None)
        if not esc:
            raise ToolError(f"unknown escalation id {esc_id}")
        if esc.get("status") != "approved":
            raise ToolError(f"escalation {esc_id} is not awaiting a handback (status {esc.get('status')})")
    rl_after = _rate_limits(cfg)
    with workspace_lock(ws):
        state = _active(store)
        esc = next(e for e in state["escalations"] if e["id"] == esc_id)
        run = {"usage": None, "seconds": None, "result": raw if isinstance(raw, dict) else None}
        out = _complete_escalation(store, state, esc, run["result"], run, rl_after, ws)
        out["usage_note"] = "Native sub-agent token usage is not visible to the orchestrator server; see the Desktop thread."
        return out


def orchestrator_status(args: dict) -> dict:
    ws, store, cfg = _ctx(args)
    with workspace_lock(ws):
        tid = args.get("task_id") or store.active_task_id()
        if not tid:
            return {"active": False, "message": "No active orchestrator task in this workspace."}
        state = store.load(tid)
        interrupted = _clear_stale_in_flight(store, state) if state["status"] == "active" else None
        out = {"active": state["status"] == "active", **_summary(state, records=15),
               "expert_usage_totals": state["expert_usage_totals"]}
        if interrupted:
            out["warning"] = f"Escalation {interrupted} was interrupted; inspect git diff for partial expert edits."
        return out


def orchestrator_finish(args: dict) -> dict:
    ws, store, cfg = _ctx(args)
    outcome = args.get("outcome")
    if outcome not in ("completed", "partial", "abandoned"):
        raise ToolError("outcome must be completed, partial or abandoned")
    with workspace_lock(ws):
        state = _active(store)
        if state.get("in_flight"):
            raise ToolError(f"escalation {state['in_flight']} is still in flight")
    rl = _rate_limits(cfg)
    with workspace_lock(ws):
        state = _active(store)
        state["status"] = "finished"
        state["finish"] = {"outcome": outcome, "summary": str(args.get("summary") or ""),
                           "acceptance_results": list(args.get("acceptance_results") or []), "at": now()}
        state["rate_limits_at_finish"] = rl
        state["hook_usage"] = usage_hook.summarise(ws, state["task_id"])
        report = render_report(state)
        rp = store.task_dir(state["task_id"]) / "REPORT.md"
        rp.write_text(report, encoding="utf-8")
        store.save(state)
        store.set_active(None)
        store.ledger({"event": "task_finished", "task_id": state["task_id"], "outcome": outcome,
                      "expert_usage_totals": state["expert_usage_totals"]})
        return {"task_id": state["task_id"], "outcome": outcome, "report_path": str(rp),
                "expert_usage_totals": state["expert_usage_totals"],
                "escalations": [{"id": e["id"], "reason": e["reason"], "status": e["status"],
                                 "usage": e.get("usage"), "seconds": e.get("seconds")} for e in state["escalations"]],
                "rate_limits_at_start": state.get("rate_limits_at_start"), "rate_limits_at_finish": rl,
                "hook_usage_by_model": state["hook_usage"],
                "measurement_notes": MEASUREMENT_NOTES}


MEASUREMENT_NOTES = [
    "Expert token counts come from `codex exec --json` turn.completed events (measured).",
    "Executor (Desktop thread) tokens are only included if the optional PostModelRequest usage hook is "
    "installed (hook_usage_by_model); otherwise they are not measured.",
    "Rate-limit percentages come from account/rateLimits/read at start/finish; they cover all Codex use on the "
    "account in that window, not only this task, and are coarse (whole percent).",
    "Token counts are not the same unit as subscription quota; no savings percentage is computed.",
]


def _pct(rl, which="primary"):
    try:
        return rl[which]["used_percent"]
    except (TypeError, KeyError):
        return None


def render_report(state: dict) -> str:
    f = state.get("finish") or {}
    lines = [f"# Orchestrator task report {state['task_id']}", "",
             f"- Outcome: **{f.get('outcome')}**", f"- Goal: {state['goal']}",
             f"- Executor model (intended, not enforced): {state['roles']['executor_model']} / "
             f"{state['roles'].get('executor_reasoning_effort')}",
             f"- Expert model: {state['roles']['expert_model']} / {state['roles']['expert_reasoning_effort']}",
             f"- Expert backend: {state['backend']}", f"- Started {state['created_at']}, finished {f.get('at')}", "",
             "## Acceptance", ""]
    for a in f.get("acceptance_results") or []:
        if isinstance(a, dict):
            lines.append(f"- [{'x' if a.get('passed') else ' '}] {a.get('criterion')} - {a.get('evidence', '')}")
        else:
            lines.append(f"- {a}")
    lines += ["", "## Escalations", "", "| id | reason | step | status | expert status | seconds | input | cached | output |",
              "|---|---|---|---|---|---|---|---|---|"]
    for e in state["escalations"]:
        u = e.get("usage") or {}
        lines.append(f"| {e['id']} | {e['reason']} | {e.get('step')} | {e.get('status')} | "
                     f"{(e.get('result') or {}).get('status')} | {e.get('seconds')} | {u.get('input_tokens', '-')} | "
                     f"{u.get('cached_input_tokens', '-')} | {u.get('output_tokens', '-')} |")
    t = state["expert_usage_totals"]
    rs, rf = state.get("rate_limits_at_start"), state.get("rate_limits_at_finish")
    lines += ["", "## Usage", "", f"- Expert runs: {t['runs']}, {t['seconds']} s",
              f"- Expert tokens: input {t['input_tokens']} (cached {t['cached_input_tokens']}), "
              f"output {t['output_tokens']} (reasoning {t['reasoning_output_tokens']})",
              f"- Usage hook (all model requests in this workspace while the task was active): "
              f"{json.dumps(state.get('hook_usage')) if state.get('hook_usage') else 'not installed / no data'}",
              f"- Plan rate limit, primary window used %: start {_pct(rs)} -> finish {_pct(rf)}",
              f"- Plan rate limit, secondary window used %: start {_pct(rs, 'secondary')} -> finish {_pct(rf, 'secondary')}",
              "", "Notes:"] + [f"- {n}" for n in MEASUREMENT_NOTES]
    lines += ["", "## Summary", "", f.get("summary") or ""]
    return "\n".join(lines) + "\n"


TOOLS = {
    "orchestrator_start": orchestrator_start,
    "orchestrator_record": orchestrator_record,
    "orchestrator_escalate": orchestrator_escalate,
    "orchestrator_handback": orchestrator_handback,
    "orchestrator_status": orchestrator_status,
    "orchestrator_finish": orchestrator_finish,
}
