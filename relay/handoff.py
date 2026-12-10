"""Render the structured handoff document given to the expert."""

from __future__ import annotations

from pathlib import Path

from . import config as cfgmod
from . import workspace as wsmod

TEMPLATES = Path(__file__).resolve().parent / "templates"

REASON_TEXT = {
    "repeated_failure": "The same verification failed twice after the executor's own fix attempts.",
    "wrong_assumption": "Something the plan assumed turned out to be missing or to behave differently.",
    "design_decision": "A design choice with real consequences that the plan did not settle.",
    "hard_subproblem": "A sub-problem the executor judged beyond what it should guess at.",
    "explicit_request": "The user explicitly asked for the expert on this point.",
}


def _bullets(items, empty="(none)") -> str:
    items = [str(i).strip() for i in (items or []) if str(i).strip()]
    return "\n".join(f"- {i}" for i in items) if items else empty


def _records_table(records: list[dict], max_evidence: int) -> str:
    rows = [r for r in records if r.get("kind") in ("attempt", "verification", "step_done")]
    if not rows:
        return "(no commands recorded)"
    out = []
    for r in rows[-30:]:
        ev = (r.get("evidence") or "").strip()
        if len(ev) > max_evidence:
            ev = ev[:max_evidence] + " ...[truncated]"
        line = f"- [{r['seq']}] step `{r.get('step') or '-'}` {r['kind']} -> **{r.get('outcome')}**: {r.get('summary', '')}"
        if r.get("command"):
            line += f"\n  - command: `{r['command']}`"
        if ev:
            line += "\n  - evidence:\n    ```\n    " + ev.replace("\n", "\n    ") + "\n    ```"
        out.append(line)
    return "\n".join(out)


def render(state: dict, esc: dict, cfg) -> str:
    ws = Path(state["workspace"])
    max_diff = int(cfg.context.get("max_diff_chars", 20000))
    max_ev = int(cfg.context.get("max_evidence_chars", 4000))
    protocol = (TEMPLATES / "expert_protocol.md").read_text(encoding="utf-8").format(
        escalation_id=esc["id"], deliverable=esc["deliverable"], wrapper=cfgmod.REPO_ROOT / "orchestrator_run.py")
    step = esc.get("step") or "-"
    sections = [
        f"# Handoff {esc['id']} for task {state['task_id']}\n",
        protocol,
        "## 1. User goal\n\n" + state["goal"].strip() + "\n",
        "### Acceptance criteria\n\n" + _bullets(state.get("acceptance_criteria")) + "\n",
        "## 2. Confirmed constraints\n\n" + _bullets(state.get("constraints")) + "\n",
        "## 3. Plan and completed work\n\nPlan:\n" + _bullets(state.get("plan")) +
        "\n\nCompleted (per executor):\n" + _bullets(esc.get("completed")) + "\n",
        "## 4. Current code state\n\n" + wsmod.snapshot_text(ws, max_diff) +
        "\nRelevant files named by the executor:\n" + _bullets(esc.get("relevant_files")) + "\n",
        "## 5. Commands run and results\n\n" + _records_table(state.get("records", []), max_ev) + "\n",
        "## 6. Failed attempts\n\n" + _bullets(esc.get("failed_attempts")) + "\n",
        "## 7. Current blocker\n\n" + f"Step: `{step}`\n\nWhy escalated: {REASON_TEXT.get(esc['reason'], esc['reason'])}\n\n" +
        (esc.get("blockers") or "").strip() + "\n",
        "## 8. What is needed from you\n\n" + esc["question"].strip() + "\n\n" +
        f"Deliverable: **{esc['deliverable']}**\n\nVerification commands to run:\n" +
        _bullets(esc.get("verification_commands"), "(none given; choose the narrowest check that proves the fix)") + "\n",
    ]
    if esc.get("notes"):
        sections.append("## Additional notes from the executor\n\n" + esc["notes"].strip() + "\n")
    prior = [e for e in state.get("escalations", []) if e["id"] != esc["id"] and e.get("result")]
    if prior:
        lines = []
        for e in prior:
            r = e["result"]
            lines.append(f"- {e['id']} ({e['reason']}, step `{e.get('step')}`): {r.get('status')} - {r.get('summary', '')}")
        sections.append("## Earlier escalations in this task\n\n" + "\n".join(lines) + "\n")
    return "\n".join(sections)
