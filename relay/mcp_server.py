"""Minimal MCP server over stdio (newline-delimited JSON-RPC 2.0). Standard library only."""

from __future__ import annotations

import json
import sys
import threading
import traceback

from . import __version__, strength
from . import config as cfgmod
from .tools import DELIVERABLES, PYTHON, REASONS, RUN_WRAPPER_COMMAND, TOOLS, ToolError

PROTOCOL_VERSION = "2025-06-18"

# Codex shows the model only about the first 250 characters of this text (in the tool list, then
# "..."), so the rule that switches orchestrator mode on comes first and is kept short.
FULL_INSTRUCTIONS = (
    "ON by default: for any task that edits code or files, follow the `orchestrator` skill without being "
    "asked (start with orchestrator_start; it resumes an active task). Skip pure questions or if the user opts out. "
    "Pass `workspace` = absolute project root. "
    "Codex Orchestrator keeps a task ledger and hands one hard sub-problem at a time to a stronger expert model."
)
LIGHT_INSTRUCTIONS = (
    "ON by default for code edits, not pure questions or user opt-outs; `workspace` = project root. "
    "Light first, bug fixes too: no task, tests via the orchestrator_runs wrapper. The `orchestrator` skill "
    "(orchestrator_start) only as orchestrator_runs says: new code in a hard area (parsing, text/Unicode, "
    "dates/time zones, floating point, concurrency, security, performance, data formats or public APIs, an "
    "unsettled design choice), 3+ files, a fix that fails the same way twice, or the user asking for the expert. "
    "Codex Orchestrator keeps a task ledger and hands one hard sub-problem at a time to a stronger expert model."
)


def build_instructions(light: bool) -> str:
    """Fixed text for a given setting, so it stays in the prompt cache for the whole session."""
    return LIGHT_INSTRUCTIONS if light else FULL_INSTRUCTIONS


LIGHT = bool(cfgmod.load(None).workflow.get("light_small_tasks", True))
INSTRUCTIONS = build_instructions(LIGHT)

WS = {"type": "string", "description": "Absolute path of the project root (the thread's working directory)."}
STRS = {"type": "array", "items": {"type": "string"}}

SCHEMAS = {
    "orchestrator_start": {
        "description": "Start (or resume) an orchestrator task in this workspace. Returns the roles, budgets and, when "
                       "resuming, the saved plan, records and escalations.",
        "properties": {
            "workspace": WS,
            "goal": {"type": "string", "description": "The user's goal in one or two sentences."},
            "acceptance_criteria": {**STRS, "description": "Checkable conditions that mean the task is done."},
            "constraints": {**STRS, "description": "Constraints confirmed with the user or the repo."},
            "plan": {**STRS, "description": "Short ordered plan; name each step so records can refer to it."},
            "force_new": {"type": "boolean", "description": "Supersede an active task instead of resuming it."},
        },
        "required": ["workspace", "goal", "acceptance_criteria"],
    },
    "orchestrator_record": {
        "description": "Record an attempt, a verification result, a note or a finished step. Returns the next "
                       "action: continue, escalate, or stop_and_report.",
        "properties": {
            "workspace": WS,
            "step": {"type": "string", "description": "Plan step name this record belongs to."},
            "kind": {"type": "string", "enum": ["attempt", "verification", "note", "step_done"]},
            "outcome": {"type": "string", "enum": ["pass", "fail", "info"]},
            "summary": {"type": "string"},
            "command": {"type": "string", "description": "The exact command that was run, if any."},
            "evidence": {"type": "string", "description": "Relevant output excerpt (error text, failing assertion)."},
        },
        "required": ["workspace", "step", "kind", "outcome", "summary"],
    },
    "orchestrator_escalate": {
        "description": "Hand ONE specific sub-problem to the expert model with a structured handoff. With the exec "
                       "backend this call blocks until the expert finishes (often 5-20 minutes) and returns its "
                       "result; do not edit files meanwhile, and if your tool runner makes you wait on it, wait with "
                       "the longest yield it allows rather than polling every few seconds (each poll is a full model "
                       "request). With the native backend it returns spawn settings instead.",
        "properties": {
            "workspace": WS,
            "reason": {"type": "string", "enum": REASONS},
            "step": {"type": "string"},
            "question": {"type": "string", "description": "The precise sub-problem the expert must solve."},
            "deliverable": {"type": "string", "enum": DELIVERABLES,
                            "description": "patch = expert edits files; decision/diagnosis = read-only advice."},
            "completed": {**STRS, "description": "Work already done and verified; the expert will not redo it."},
            "failed_attempts": {**STRS, "description": "What was tried and how it failed."},
            "blockers": {"type": "string", "description": "What exactly is blocking, with evidence."},
            "relevant_files": {**STRS, "description": "Workspace-relative paths the expert should start from."},
            "verification_commands": {**STRS, "description": "Commands that prove the sub-problem is solved."},
            "notes": {"type": "string"},
        },
        "required": ["workspace", "reason", "step", "question", "deliverable", "failed_attempts", "blockers"],
    },
    "orchestrator_handback": {
        "description": "Native backend only: record the JSON result returned by the orchestrator_expert sub-agent.",
        "properties": {
            "workspace": WS,
            "escalation_id": {"type": "string"},
            "expert_result": {"description": "The expert's JSON result (object, or the raw text if it is not JSON)."},
        },
        "required": ["workspace", "escalation_id", "expert_result"],
    },
    "orchestrator_status": {
        "description": "Show the active (or a given) task: plan, step stats, recent records, escalations, budget. "
                       "Use it to resume after an interruption.",
        "properties": {"workspace": WS, "task_id": {"type": "string"}},
        "required": ["workspace"],
    },
    "orchestrator_finish": {
        "description": "Close the task after checking the acceptance criteria. Writes REPORT.md with usage.",
        "properties": {
            "workspace": WS,
            "outcome": {"type": "string", "enum": ["completed", "partial", "abandoned"]},
            "summary": {"type": "string"},
            "acceptance_results": {"type": "array", "items": {
                "type": "object",
                "properties": {"criterion": {"type": "string"}, "passed": {"type": "boolean"},
                               "evidence": {"type": "string"}},
                "required": ["criterion", "passed"]}},
        },
        "required": ["workspace", "outcome", "acceptance_results"],
    },
    "orchestrator_runs": {
        "description": "Read back saved command runs from the run wrapper: list recent runs, search one run's raw "
                       "log (substring or regex, with line numbers and context), or expand a line range. Each run "
                       "has its own id and timestamp; results from older runs are never reused. "
                       f"Run tests through the wrapper in your shell: {RUN_WRAPPER_COMMAND} "
                       f"[--step <plan step>] -- {PYTHON} -m unittest -v (or -- pytest / npm run <test script> / "
                       "npx playwright test / jest / vitest run; it shows every failure in full, keeps the "
                       "raw log and flags repeated failures; without a task it records nothing else). To check "
                       "whether a failure is flaky, add --repeat N (one call runs it N times and compares); never "
                       "loop raw test commands. Light mode (no task, just this wrapper) is the default for routine "
                       "edits and for bug fixes, even before the cause is known. Use orchestrator_start (so a hard "
                       "part can go to the expert) only when: the new code you write is in a hard area (parsing, "
                       "text/Unicode, dates/time zones, floating point, concurrency, security, performance, data "
                       "formats or public APIs) or needs an unsettled design choice, which is never light, however "
                       "small; the change grows to 3+ files; a fix fails the same way twice; or the user asks for "
                       "the expert. Then switch to orchestrator_start, saying what you already did.",
        "properties": {
            "workspace": WS,
            "action": {"type": "string", "enum": ["list", "search", "expand"]},
            "run_id": {"type": "string"},
            "query": {"type": "string", "description": "search: text to find (case-insensitive)."},
            "regex": {"type": "boolean", "description": "search: treat query as a regular expression."},
            "context": {"type": "integer", "description": "search: lines of context around each hit (default 2)."},
            "max_hits": {"type": "integer"},
            "start": {"type": "integer", "description": "expand: first line number (1-based)."},
            "count": {"type": "integer", "description": "expand: number of lines (max 2000)."},
            "limit": {"type": "integer", "description": "list: number of runs (default 10)."},
        },
        "required": ["workspace", "action"],
    },
    "orchestrator_issue": {
        "description": "Track review findings and failures across runs. report: record a finding (a known title "
                       "returns the existing issue, not a new one). update: change status (fixed/wontfix need "
                       "evidence; failing-test issues change only through runs) or log an attempt with its "
                       "strategy. list: issues by status.",
        "properties": {
            "workspace": WS,
            "action": {"type": "string", "enum": ["list", "report", "update"]},
            "title": {"type": "string"},
            "evidence": {"type": "string"},
            "issue_id": {"type": "string"},
            "status": {"type": "string", "enum": ["open", "fixed", "wontfix", "escalated", "attempt"]},
            "strategy": {"type": "string", "description": "update/attempt: what this attempt does differently."},
        },
        "required": ["workspace", "action"],
    },
    "orchestrator_observe": {
        "description": "Read-only consumption report for this thread from its local Codex session log: model, "
                       "effort, speed tier, requests, actual tokens, tool output bytes (and a separate bytes/4 "
                       "estimate), repeated commands and reads, sub-sessions, expert runs, account quota "
                       "percentages. Missing data is reported as unknown.",
        "properties": {"workspace": WS,
                       "scope": {"type": "string", "enum": ["task", "thread"],
                                 "description": "task (default): since the active task started; thread: whole log."}},
        "required": ["workspace"],
    },
    "orchestrator_audit": {
        "description": "Read-only audit of what Codex sends on every turn: speed tier, instruction files (size, "
                       "over the project-doc limit), skill descriptions, duplicated lines, possible conflicting "
                       "rules, stale references, and this plugin's own instruction/tool size. Changes nothing.",
        "properties": {"workspace": WS},
        "required": ["workspace"],
    },
    "orchestrator_index": {
        "description": "Map of the project's own Markdown docs (headings with line ranges, kept current by file "
                       "hash). outline: list sections; lookup: find sections for a topic, then read only those "
                       "lines instead of whole files.",
        "properties": {"workspace": WS,
                       "action": {"type": "string", "enum": ["outline", "lookup"]},
                       "query": {"type": "string"},
                       "depth": {"type": "integer", "description": "outline: heading depth (default 2)."},
                       "limit": {"type": "integer"}},
        "required": ["workspace"],
    },
}


def tool_list() -> list[dict]:
    return [{"name": name, "description": s["description"],
             "inputSchema": {"type": "object", "properties": s["properties"], "required": s["required"]}}
            for name, s in SCHEMAS.items()]


class Server:
    def __init__(self, inp=None, out=None):
        self.inp = inp or sys.stdin
        self.out = out or sys.stdout
        self.write_lock = threading.Lock()
        self.threads: list[threading.Thread] = []

    def send(self, msg: dict) -> None:
        data = json.dumps({"jsonrpc": "2.0", **msg}, ensure_ascii=False)
        with self.write_lock:
            self.out.write(data + "\n")
            self.out.flush()

    def handle(self, msg: dict) -> None:
        method = msg.get("method")
        mid = msg.get("id")
        if mid is None:
            return  # notification (initialized, cancelled, ...)
        try:
            if method == "initialize":
                client_ver = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL_VERSION
                self.send({"id": mid, "result": {
                    "protocolVersion": client_ver,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "codex-orchestrator", "version": __version__},
                    "instructions": INSTRUCTIONS}})
            elif method == "ping":
                self.send({"id": mid, "result": {}})
            elif method == "tools/list":
                self.send({"id": mid, "result": {"tools": tool_list()}})
            elif method == "tools/call":
                params = msg.get("params") or {}
                t = threading.Thread(target=self._call, args=(mid, params), daemon=True)
                t.start()
                self.threads.append(t)
            else:
                self.send({"id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}})
        except Exception as exc:  # noqa: BLE001
            self.send({"id": mid, "error": {"code": -32603, "message": str(exc)}})

    def _call(self, mid, params: dict) -> None:
        name = params.get("name")
        args = dict(params.get("arguments") or {})
        # internal, not part of the tool schema: who is calling, for the expert-strength check
        args["_thread_id"] = strength.thread_id_from_call(params)
        args["_thread_from_call"] = strength.thread_from_call(params)
        fn = TOOLS.get(name)
        if fn is None:
            self.send({"id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}})
            return
        try:
            result = fn(args)
            text = json.dumps(result, ensure_ascii=False, indent=1)
            self.send({"id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": False}})
        except (ToolError, ValueError) as exc:
            self.send({"id": mid, "result": {"content": [{"type": "text", "text": f"orchestrator error: {exc}"}],
                                             "isError": True}})
        except Exception as exc:  # noqa: BLE001
            sys.stderr.write(traceback.format_exc())
            self.send({"id": mid, "result": {"content": [{"type": "text", "text": f"orchestrator internal error: {exc}"}],
                                             "isError": True}})

    def serve(self) -> None:
        for line in self.inp:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            self.handle(msg)
        for t in self.threads:
            t.join(timeout=5)


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    Server().serve()
