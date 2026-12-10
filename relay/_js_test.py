"""Command detection and result fields shared by the Jest and Vitest adapters."""

from __future__ import annotations

import re
import shlex
from collections import Counter
from pathlib import Path

from .playwright_adapter import _scripts

_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_SHELL = re.compile(r"[;&|<>`$()\r\n]")
_COUNT = re.compile(r"(\d+) ([a-z]+(?: [a-z]+)?)")


def _name(command: str) -> str:
    return command.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _launcher(command: str) -> str:
    return _name(command).removesuffix(".exe").removesuffix(".cmd")


def _command(argv: list[str], cwd: Path | None) -> tuple[str, list[str]]:
    if not argv:
        return "", []
    name, *args = argv
    launcher = _launcher(name)
    if launcher == "node" and args:
        return {"jest.js": "jest", "vitest.mjs": "vitest"}.get(_name(args[0]), ""), args[1:]
    if launcher == "npx":
        while args and args[0] in ("-y", "--yes", "--no-install"):
            args = args[1:]
        if args[:1] == ["--"]:
            args = args[1:]
        return (_launcher(args[0]), args[1:]) if args else ("", [])
    if launcher in ("pnpm", "yarn") and args[:1] == ["exec"]:
        args = args[1:]
        if args[:1] == ["--"]:
            args = args[1:]
        return (_launcher(args[0]), args[1:]) if args else ("", [])
    if launcher in ("npm", "pnpm", "yarn") and args:
        if args[0] in ("run", "run-script"):
            args = args[1:]
            if not args:
                return "", []
        elif args[0] != "test" and launcher == "npm":
            return "", []
        script, *forwarded = args
        try:
            scripts = _scripts(cwd) if cwd is not None else {}
        except UnicodeError:
            return "", []
        if isinstance(scripts, dict) and script in scripts:
            command = scripts[script]
            if not isinstance(command, str) or _SHELL.search(command):
                return "", []
            try:
                tokens = [token[1:-1] if token.startswith(("'", '"')) else token
                          for token in shlex.split(command, posix=False)]
            except ValueError:
                return "", []
            if not tokens:
                return "", []
            if _launcher(tokens[0]) in ("npm", "pnpm", "yarn") and tokens[1:2] != ["exec"]:
                return "", []
            if forwarded[:1] == ["--"]:
                forwarded = forwarded[1:]
            return _command(tokens + forwarded, None)
        if launcher in ("pnpm", "yarn") and script in ("jest", "vitest"):
            return script, forwarded
        return "", []
    return launcher, args


def detect_runner(runner: str, argv: list[str], cwd: Path | None) -> bool:
    name, args = _command(argv, cwd)
    if name != runner:
        return False
    # Watch flags before a positional separator can change even an explicit run command.
    args = args[:args.index("--")] if "--" in args else args
    for arg in args:
        flag, _, value = arg.partition("=")
        if flag in ("--watch", "--watchAll", "--watch-all", "-w") and value != "false":
            # Jest uses -w for maxWorkers.
            if flag != "-w" or runner == "vitest":
                return False
    if runner == "jest":
        return True
    if "watch" in args or "dev" in args:
        return False
    # A bare invocation can watch depending on config and whether stdin is a TTY.
    return args[:1] == ["run"] or any(arg in ("--run", "--run=true", "--watch=false", "--no-watch")
                                      for arg in args)


def lines_of(text: str) -> list[str]:
    return _ANSI.sub("", text.replace("\r\n", "\n")).split("\n")


def file_id(path: str) -> str:
    return path.strip().replace("\\", "/").removeprefix("./")


def test_id(path: str, title: str) -> str:
    return f"{file_id(path)}::{title.strip()}"


def count_items(items: list[str], allowed: set[str]) -> Counter:
    counts = Counter()
    for item in items:
        match = _COUNT.fullmatch(item)
        if not match or match[2] not in allowed or match[2] in counts:
            raise ValueError("unrecognised or repeated count")
        counts[match[2]] = int(match[1])
    return counts


def failure(kind: str, target: str, lines: list[str], body: list[str]) -> dict:
    message = next((line.strip() for line in body if line.strip()), "")
    if not message:
        raise ValueError("empty failure block")
    match = re.match(r"([\w.]+):(?: |$)", message)
    return {"kind": kind, "test": target, "test_id": target, "subtest": None,
            "exception": match[1] if match else "", "message": message,
            "text": "\n".join(lines).rstrip("\n")}


def result(summary: list[str], seconds: float, tests: Counter, blocks: list[dict], other: list[str],
           named: dict[str, Counter], exit_code: int | None, *, verbose: bool) -> dict:
    failed, errors = tests["failed"], sum(block["kind"] == "ERROR" for block in blocks)
    if exit_code is not None and (exit_code < 0 or (exit_code == 0 and (failed or errors))):
        raise ValueError("summary contradicts the process exit code")
    status = "failed" if failed or errors else "passed" if tests.total() else "no_tests"
    if status == "passed" and exit_code not in (None, 0):
        status = "failed_exit_code"
    failed_ids = {block["test_id"] for block in blocks}
    seen = failed_ids.union(*named.values())
    passed = set(named["passed"]) - failed_ids
    skipped = [{"test": target, "test_id": target, "reason": "todo" if outcome == "todo" else ""}
               for outcome in ("skipped", "todo") for target in named[outcome]]
    return {
        "ok": True, "status": status, "summary_line": "\n".join(summary), "ran": tests.total(),
        "seconds": seconds, "passed": tests["passed"], "failures": failed, "errors": errors,
        "skipped": tests["skipped"] + tests["todo"], "expected_failures": tests["expected fail"],
        "unexpected_successes": 0, "failures_detail": blocks, "skipped_detail": skipped,
        "warnings": [], "other_output": other, "verbose": verbose,
        "passed_test_ids": sorted(passed), "seen_test_ids": sorted(seen),
    }


def named_outcomes() -> dict[str, Counter]:
    return {outcome: Counter() for outcome in ("passed", "failed", "skipped", "todo", "expected fail")}
