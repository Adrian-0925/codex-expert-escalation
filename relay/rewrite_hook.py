"""Optional Codex `PreToolUse` hook: run the thread's own test commands through the run wrapper.

When a thread types a plain test command (`python -m unittest ...`, `pytest ...`, `playwright test ...`, or an
npm/pnpm/yarn script that runs Playwright) instead of the wrapper, this hook rewrites it to

    python -X utf8 "<plugin>/orchestrator_run.py" -- <the same command>

so the output is condensed and the run is logged and tracked like any wrapped run. It is
deliberately narrow:

- only the `Bash` tool (shell commands; Codex matches unified exec as Bash too);
- only the script's last statement is wrapped, and only when it is a simple command (no `;`, `|`,
  `&`, redirection, `$`, backticks or brackets). Statements before it (typically `$env:X = ...`
  and output-encoding lines) are kept byte for byte and run first in the same shell, so the
  wrapped command inherits them;
- the script is left alone when it cannot be split with certainty: a here-string, unbalanced
  quotes or brackets, a line continuation, or a script that already uses the wrapper;
- the last statement must be one the wrapper has an adapter for (the same `runs.adapter_for` check);
- on any doubt or error it prints nothing and exits 0, so Codex runs the original command.

Output follows the Codex hooks documentation: hookSpecificOutput with permissionDecision "allow"
and updatedInput.command.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

from . import runs
from .codex_cli import python_script_command

WRAPPER = Path(__file__).resolve().parent.parent / "orchestrator_run.py"
_UNSAFE = re.compile(r"[;|&<>`$(){}\[\]\r\n]")


def _tokens(command: str) -> list[str] | None:
    try:
        if sys.platform != "win32":
            return shlex.split(command)
        toks = shlex.split(command, posix=False)
    except ValueError:
        return None
    return [t[1:-1] if len(t) > 1 and t[0] == t[-1] and t[0] in "\"'" else t for t in toks]


_EXIT_CODE = re.compile(r"exit\s+\$LASTEXITCODE", re.I)  # passes the wrapper's (= the command's) exit code on


def _statements(script: str) -> list[tuple[int, int]] | None:
    """(start, end) of each non-empty top-level statement, or None when the script cannot be split
    with certainty. Statements end at a newline or `;` outside quotes and brackets."""
    if re.search(r"@['\"]\s*$|^\s*['\"]@", script, re.M):
        return None  # PowerShell here-string
    quote, depth = None, 0
    bounds = [0]
    for i, ch in enumerate(script):
        if sys.platform != "win32" and ch == "\\" and quote != "'":
            return None  # An escaped character can change the shell's statement boundaries.
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth < 0:
                return None
        elif ch in ";\n" and depth == 0:
            if ch == "\n" and script[:i].rstrip("\r").endswith(("`", "\\", "|")):
                return None  # line continuation
            bounds.append(i + 1)
    if quote or depth:
        return None
    # Each statement runs from its start to just before the next separator (or the end).
    ends = [b - 1 for b in bounds[1:]] + [len(script)]
    return [(a, e) for a, e in zip(bounds, ends) if script[a:e].strip()]


def _target(script: str) -> tuple[int, int] | None:
    """Span of the statement to wrap: the last one, or the one before a final `exit $LASTEXITCODE`."""
    st = _statements(script)
    if not st:
        return None
    if len(st) > 1 and _EXIT_CODE.fullmatch(script[st[-1][0]:st[-1][1]].strip()):
        return st[-2]
    return st[-1]


def rewrite(payload: dict) -> str | None:
    """The wrapped script, or None to leave the tool call unchanged."""
    if payload.get("hook_event_name") not in (None, "PreToolUse") or payload.get("tool_name") != "Bash":
        return None
    tin = payload.get("tool_input")
    script = tin.get("command") if isinstance(tin, dict) else None
    if not isinstance(script, str) or not script.strip() or "orchestrator_run" in script:
        return None
    span = _target(script)
    if span is None:
        return None
    raw = script[span[0]:span[1]]
    cmd = raw.strip()
    if _UNSAFE.search(cmd):
        return None
    argv = _tokens(cmd)
    if not argv:
        return None
    cwd = Path(payload["cwd"]) if isinstance(payload.get("cwd"), str) else None
    if runs.adapter_for(argv, cwd) is None:
        return None
    lead = raw[: len(raw) - len(raw.lstrip())]
    trail = raw[len(raw.rstrip()):]
    return f"{script[:span[0]]}{lead}{python_script_command(WRAPPER)} -- {cmd}{trail}{script[span[1]:]}"


def main() -> None:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace") or "{}")
        new = rewrite(payload) if isinstance(payload, dict) else None
        if new:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": {**payload["tool_input"], "command": new},
            }}))
            sys.stdout.flush()
    except Exception:  # noqa: BLE001  never break the Codex turn
        pass
    sys.exit(0)
