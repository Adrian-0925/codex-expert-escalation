"""Failure and review issue tracking for one workspace (.relay/issues.json).

An issue keeps its identity across runs and tasks, so a known problem is reported as known,
not as a new finding. Each observation stores its evidence, the run that produced it and the
code version it ran against. From that the module tells apart:

  new_evidence      the failure changed (different exception or message) or the code changed
                    and the failure moved: progress, the streak resets
  no_code_change    the same failure again on the same code version (a plain rerun)
  same_failure      the code changed but the failure is identical, and no new strategy was given

Only `same_failure` (a fix was tried and failed the same way) adds to the issue's stale streak; at
the threshold the issue is `stuck` and the advice is to diagnose, change strategy or escalate.
`no_code_change` adds to a separate rerun streak: rerunning unchanged code proves the failure is
reproducible (not flaky) but is no failed fix, so at the threshold the advice is only to stop
rerunning and diagnose it, never to escalate. Nothing here ever marks an issue as solved on its
own: a test issue becomes `passing` only when a later run shows that test passing, and a review
issue becomes `fixed` only when the thread reports it with evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .state import atomic_write, now

OPEN = ("open", "regressed", "stuck")


def _path(ws: Path) -> Path:
    return ws / ".relay" / "issues.json"


def load(ws: Path) -> dict:
    p = _path(ws)
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"next": 1, "issues": {}}


def save(ws: Path, data: dict) -> None:
    atomic_write(_path(ws), json.dumps(data, ensure_ascii=False, indent=2))


def _norm(msg: str) -> str:
    """Message with volatile parts (addresses, numbers in paths/timings) blurred, for comparison."""
    msg = re.sub(r"0x[0-9a-fA-F]+", "0x?", msg or "")
    msg = re.sub(r"\d+\.\d+s\b", "?s", msg)
    return msg.strip()


def _digest(text: str) -> str:
    return hashlib.sha1(_norm(text).encode("utf-8")).hexdigest()[:12]


def _find(data: dict, key: str) -> dict | None:
    for iss in data["issues"].values():
        if iss["key"] == key:
            return iss
    return None


def _new(data: dict, key: str, **fields) -> dict:
    iid = f"I{data['next']}"
    data["next"] += 1
    iss = {"id": iid, "key": key, "status": "open", "created_at": now(), "observations": [],
           "attempts": [], "stale_streak": 0, **fields}
    data["issues"][iid] = iss
    return iss


def observe_run(ws: Path, meta: dict, parsed: dict, strategy: str | None = None,
                threshold: int = 2) -> dict:
    """Update issues from one parsed test run. Returns a summary for the run's output."""
    data = load(ws)
    cv = meta["code_version"]["id"]
    out = {"new": [], "known": [], "stale": [], "reproducible": [], "passing": [], "advice": [], "verdicts": {}}
    failing_keys = set()
    for b in parsed["failures_detail"]:
        # Playwright headers carry file:line:col, which moves when code is edited; use the stable id.
        key = f"test:{b['kind']}:{b['test_id'] if 'number' in b else b['test']}"
        failing_keys.add(key)
        iss = _find(data, key)
        evidence = b["message"] or b["text"][-300:]
        obs = {"run_id": meta["run_id"], "at": meta["started_at"], "code_version": cv,
               "evidence": evidence[:1000], "evidence_digest": _digest(b["exception"] + "|" + b["message"]),
               "strategy": strategy}
        if iss is None:
            iss = _new(data, key, kind="test", title=f"{b['kind']}: {b['test']}", test_id=b["test_id"])
            obs["verdict"] = "first_seen"
            out["new"].append(iss["id"])
        else:
            prev = next((o for o in reversed(iss["observations"]) if o.get("verdict") != "passing"), None)
            if prev is None or iss["status"] == "passing":
                obs["verdict"] = "regressed"
                iss["status"] = "regressed"
                iss["stale_streak"] = 0
            elif prev["code_version"] == cv:
                obs["verdict"] = "no_code_change"
            elif prev["evidence_digest"] != obs["evidence_digest"]:
                obs["verdict"] = "new_evidence"
            elif strategy and strategy != prev.get("strategy"):
                obs["verdict"] = "same_failure_new_strategy"
            else:
                obs["verdict"] = "same_failure"
            if obs["verdict"] == "same_failure":
                iss["stale_streak"] += 1
            elif obs["verdict"] not in ("regressed", "no_code_change"):
                iss["stale_streak"] = 0
            if obs["verdict"] == "no_code_change":
                iss["rerun_streak"] = iss.get("rerun_streak", 0) + 1
            else:
                iss["rerun_streak"] = 0
            out["known"].append(f"{iss['id']} ({obs['verdict']})")
        out["verdicts"][iss["id"]] = obs["verdict"]
        iss.pop("unconfirmed_noted", None)  # failing again: a later quiet run may note it again
        if strategy:
            iss["attempts"].append({"run_id": meta["run_id"], "code_version": cv, "strategy": strategy})
        iss["observations"].append(obs)
        iss["last_seen"] = meta["started_at"]
        if iss["stale_streak"] >= threshold:
            iss["status"] = "stuck"
            out["stale"].append(iss["id"])
        else:
            if iss.get("rerun_streak", 0) >= threshold:
                out["reproducible"].append(iss["id"])
            if iss["status"] not in ("regressed",):
                iss["status"] = "open"
    # Tests seen passing in this run close nothing; they move the issue to "passing" with evidence.
    passed = set(parsed.get("passed_test_ids") or [])
    for iss in data["issues"].values():
        if iss.get("kind") != "test" or iss["status"] not in OPEN or iss["key"] in failing_keys:
            continue
        if iss.get("test_id") in passed:
            iss["status"] = "passing"
            iss["observations"].append({"run_id": meta["run_id"], "at": meta["started_at"], "code_version": cv,
                                        "verdict": "passing", "evidence": "test reported ok in this run"})
            out["passing"].append(iss["id"])
    if out["stale"]:
        out["advice"].append(
            f"{', '.join(out['stale'])}: the same failure has come back {threshold}+ times without new evidence "
            "or a change of strategy. Do not rerun or retry the same fix. Diagnose first (smaller reproduction, "
            "print the actual values), change the approach, or escalate with reason repeated_failure.")
    if out["reproducible"]:
        out["advice"].append(
            f"{', '.join(out['reproducible'])}: failed the same way on every run of unchanged code, so it is "
            "reproducible, not flaky. Rerunning will not change it: stop rerunning, read the traceback and the "
            "code, and fix the cause yourself. This is not a reason to escalate; only a fix that then fails the "
            "same way is.")
    # Only issues that failed in the previous run of this same command are worth a note, and each
    # only once: older issues from other commands would just repeat the same line on every run.
    unconfirmed = [i["id"] for i in data["issues"].values()
                   if i.get("kind") == "test" and i["status"] in OPEN and i["key"] not in failing_keys
                   and i.get("test_id") not in passed and _failed_last_with(ws, i, meta["command"])
                   and not i.get("unconfirmed_noted")]
    if unconfirmed and not parsed.get("verbose"):
        for iid in unconfirmed:
            data["issues"][iid]["unconfirmed_noted"] = meta["run_id"]
        shown = ", ".join(unconfirmed[:5]) + (f" and {len(unconfirmed) - 5} more" if len(unconfirmed) > 5 else "")
        out["advice"].append(f"{shown}: not listed as failing, but this run was not verbose, so a pass is not "
                             "confirmed. Rerun with -v to confirm.")
    save(ws, data)
    return out


def _failed_last_with(ws: Path, iss: dict, command: list[str]) -> bool:
    """Did this issue's latest failing observation come from a run of the same command?"""
    last = next((o for o in reversed(iss["observations"]) if o.get("verdict") != "passing"), None)
    if not last or not last.get("run_id"):
        return False
    try:
        meta = json.loads((ws / ".relay" / "runs" / last["run_id"] / "meta.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return _same_command(meta.get("command") or [], command)


_NOISE_FLAGS = {"-v", "--verbose", "-q", "--quiet", "-B"}


def _same_command(a: list[str], b: list[str]) -> bool:
    """Same command apart from verbosity flags (a -v rerun of a quiet run is the same run)."""
    return [x for x in a if x not in _NOISE_FLAGS] == [x for x in b if x not in _NOISE_FLAGS]


def summary_lines(s: dict) -> list[str]:
    lines = []
    if s["new"] or s["known"] or s["passing"]:
        parts = []
        if s["new"]:
            parts.append("new " + ", ".join(s["new"]))
        if s["known"]:
            parts.append("known " + ", ".join(s["known"]))
        if s["passing"]:
            parts.append("now passing " + ", ".join(s["passing"]))
        lines.append("issues: " + "; ".join(parts))
    lines += [f"advice: {a}" for a in s["advice"]]
    return lines


def report(ws: Path, title: str, evidence: str, code_version: str, kind: str = "review") -> dict:
    """Record a review finding. The same title again returns the existing issue, not a new one."""
    if not title.strip() or not evidence.strip():
        raise ValueError("title and evidence are required")
    data = load(ws)
    key = f"{kind}:{_norm(title).lower()}"
    iss = _find(data, key)
    if iss is not None:
        iss["observations"].append({"at": now(), "code_version": code_version, "evidence": evidence[:1000],
                                    "verdict": "reported_again"})
        save(ws, data)
        return {"issue": iss["id"], "already_reported": True, "status": iss["status"]}
    iss = _new(data, key, kind=kind, title=title.strip())
    iss["observations"].append({"at": now(), "code_version": code_version, "evidence": evidence[:1000],
                                "verdict": "first_seen"})
    save(ws, data)
    return {"issue": iss["id"], "already_reported": False, "status": "open"}


def update(ws: Path, issue_id: str, status: str, evidence: str, code_version: str,
           strategy: str | None = None) -> dict:
    """Thread-reported status change. 'fixed' and 'wontfix' need evidence; test issues cannot be
    set to fixed by hand (a passing run does that)."""
    data = load(ws)
    iss = data["issues"].get(issue_id)
    if iss is None:
        raise ValueError(f"no such issue: {issue_id}")
    if status not in ("open", "fixed", "wontfix", "escalated", "attempt"):
        raise ValueError("status must be open, fixed, wontfix, escalated or attempt")
    if status in ("fixed", "wontfix") and not evidence.strip():
        raise ValueError("evidence is required to mark an issue fixed or wontfix")
    if status == "fixed" and iss.get("kind") == "test":
        raise ValueError("test issues become passing only through a run that shows the test passing "
                         "(run it with the orchestrator run wrapper)")
    if status == "attempt":
        iss["attempts"].append({"at": now(), "code_version": code_version, "strategy": strategy or evidence})
    else:
        iss["status"] = status
        iss["observations"].append({"at": now(), "code_version": code_version, "evidence": evidence[:1000],
                                    "verdict": status})
    save(ws, data)
    return {"issue": issue_id, "status": iss["status"]}


def overview(ws: Path) -> dict:
    data = load(ws)
    by = {}
    for iss in data["issues"].values():
        by.setdefault(iss["status"], []).append(
            {"id": iss["id"], "title": iss["title"], "stale_streak": iss.get("stale_streak", 0),
             "last_seen": iss.get("last_seen") or iss.get("created_at")})
    return by
