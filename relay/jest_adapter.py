"""Conservative adapter for Jest's default, verbose and agent output."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from . import _js_test as js

_LABELS = ("Test Suites:", "Tests:", "Snapshots:", "Time:")
_TOTAL = re.compile(r"(?:(\d+) of )?(\d+) total")
_TIME = re.compile(r"(\d+(?:\.\d+)?) s(?:, estimated \d+(?:\.\d+)? s)?")
_FILE = re.compile(r" ?(PASS|FAIL|SKIP) +(.+?)(?: \((?:\d+(?:\.\d+)? s|\d+ MB heap size)(?:, \d+ MB heap size)?\))?")
_BULLET = re.compile(r"  ● (.+)")
_NAMED = re.compile(r"((?:  )+)([✓√✕×○✎]) (.+)")
_INDENT = re.compile(r"((?:  )+)(\S.*)")
_ELAPSED = re.compile(r" \(\d+(?:\.\d+)? (?:ms|s)\)$")
_OUTCOMES = {"✓": "passed", "√": "passed", "✕": "failed", "×": "failed", "○": "skipped", "✎": "todo"}
_SUITE_ERROR = "Test suite failed to run"
_REPEATED = "Summary of all failing tests"


def detect(argv: list[str], cwd: Path | None = None) -> bool:
    return js.detect_runner("jest", argv, cwd)


def _counts(text: str, allowed: set[str]) -> tuple[Counter, re.Match]:
    *items, tail = text.split(", ")
    total = _TOTAL.fullmatch(tail)
    if total is None:
        raise ValueError("missing total")
    return js.count_items(items, allowed), total


def _summary(lines: list[str]) -> tuple[int, Counter, Counter, float]:
    indices = [i for i, line in enumerate(lines) if line.startswith(_LABELS)]
    if (len(indices) != len(_LABELS) or indices != list(range(indices[0], indices[0] + len(_LABELS)))
            or not all(lines[i].startswith(label) for i, label in zip(indices, _LABELS))):
        raise ValueError("no single final suite, test, snapshot and time summary")
    start = indices[0]
    values = [lines[i].removeprefix(label).strip() for i, label in zip(indices, _LABELS)]
    suites, suite_total = _counts(values[0], {"passed", "failed", "skipped"})
    tests, test_total = _counts(values[1], set(js.named_outcomes()) - {"expected fail"})
    snapshots, snap_total = _counts(values[2], {"failed", "passed", "updated", "written", "obsolete", "removed",
                                               "file obsolete", "files obsolete", "file removed", "files removed"})
    completed = suites["passed"] + suites["failed"]
    time = _TIME.fullmatch(values[3])
    if (suites.total() != int(suite_total[2])
            or int(suite_total[1] or suite_total[2]) != completed
            or test_total[1] or tests.total() != int(test_total[2])
            or snap_total[1] or sum(snapshots[k] for k in ("failed", "passed", "updated", "written")) != int(snap_total[2])
            or (snapshots["failed"] and not tests["failed"]) or not time):
        raise ValueError("summary totals disagree")
    return start, suites, tests, float(time[1])


def _named_rows(path: str, lines: list[str], named: dict[str, Counter]) -> list[str]:
    """Jest indents each describe level by two spaces. Keep other output in place."""
    if not any(_NAMED.fullmatch(line) for line in lines):
        return [line for line in lines if line.strip()]
    headings: dict[int, str] = {}
    pending: dict[int, int] = {}
    consumed = set()
    for i, line in enumerate(lines):
        match = _NAMED.fullmatch(line)
        indent = _INDENT.fullmatch(line)
        if not indent:
            continue
        depth = len(indent[1]) // 2
        headings = {level: title for level, title in headings.items() if level < depth}
        pending = {level: index for level, index in pending.items() if level < depth}
        if not match:
            headings[depth] = indent[2]
            pending[depth] = i
            continue
        if len(headings) != depth - 1:
            raise ValueError("incomplete verbose title chain")
        outcome = _OUTCOMES[match[2]]
        title = _ELAPSED.sub("", match[3])
        if outcome in ("skipped", "todo"):
            title = title.removeprefix(outcome + " ")
        target = js.test_id(path, " › ".join([*headings.values(), title]))
        named[outcome][target] += 1
        consumed.update(pending.values())
        consumed.add(i)
    return [line for i, line in enumerate(lines) if i not in consumed and line.strip()]


def _reports(lines: list[str], named: dict[str, Counter]) -> tuple[Counter, list[dict], list[str]]:
    headers = [(i, match) for i, line in enumerate(lines) if (match := _FILE.fullmatch(line))]
    other = [line for line in lines[:headers[0][0] if headers else len(lines)] if line.strip()]
    if any(_BULLET.fullmatch(line) for line in other):
        raise ValueError("failure or console block has no file header")
    files, blocks, paths = Counter(), [], set()
    for (start, header), (end, _) in zip(headers, headers[1:] + [(len(lines), None)]):
        state, path = header.groups()
        path = js.file_id(path)
        if not path or path in paths:
            raise ValueError("empty or repeated file header")
        paths.add(path)
        files[state] += 1
        heads = [(i, match[1]) for i in range(start + 1, end) if (match := _BULLET.fullmatch(lines[i]))]
        first = heads[0][0] if heads else end
        other += _named_rows(path, lines[start + 1:first], named)
        if state != "PASS":
            other.append(lines[start])
        failures = [title for _, title in heads if title != "Console"]
        if bool(failures) != (state == "FAIL") or (_SUITE_ERROR in failures and len(failures) != 1):
            raise ValueError("file verdict disagrees with its failure blocks")
        for (begin, title), (stop, _) in zip(heads, heads[1:] + [(end, "")]):
            if title == "Console":
                other += lines[begin:stop]
                continue
            is_error = title == _SUITE_ERROR
            target = path if is_error else js.test_id(path, title)
            body = lines[begin + 1:stop]
            if not any(line.startswith("    ") and line.strip() for line in body):
                raise ValueError("missing Jest failure detail")
            blocks.append(js.failure("ERROR" if is_error else "FAIL", target, lines[begin:stop], body))
    return files, blocks, other


def parse(text: str, exit_code: int | None) -> dict:
    try:
        lines = js.lines_of(text)
        start, suites, tests, seconds = _summary(lines)
        if any(line.lstrip().startswith(("Watch Usage", "No tests found related to files changed")) for line in lines):
            raise ValueError("watch output")
        progress = lines[:start]
        repeated = None
        if _REPEATED in progress:
            if progress.count(_REPEATED) != 1:
                raise ValueError("repeated failure summary")
            split = progress.index(_REPEATED)
            progress, repeated = progress[:split], progress[split + 1:]
        named = js.named_outcomes()
        files, blocks, other = _reports(progress, named)
        failures = Counter(block["test_id"] for block in blocks if block["kind"] == "FAIL")
        if (files["FAIL"] != suites["failed"] or files["PASS"] not in (0, suites["passed"])
                or files["SKIP"] > suites["skipped"] or failures.total() != tests["failed"]
                or any(n != 1 for n in failures.values()) or suites["passed"] > tests["passed"] + tests["todo"]
                or suites["skipped"] > tests["skipped"] + tests["todo"]):
            raise ValueError("file verdicts or failure blocks disagree with the summary")
        if repeated is not None:
            repeated_files, copies, repeated_output = _reports(repeated, js.named_outcomes())
            repeat_details = Counter((b["test_id"], b["text"].rstrip()) for b in copies)
            details = Counter((b["test_id"], b["text"].rstrip()) for b in blocks)
            if (not copies or repeated_files != Counter(FAIL=files["FAIL"])
                    or any(not _FILE.fullmatch(line) for line in repeated_output)
                    or repeat_details != details):
                raise ValueError("repeated failure blocks differ")
        verbose = any(named.values())
        if named["failed"] - failures or any(ids.total() > tests[outcome] for outcome, ids in named.items()):
            raise ValueError("verbose test verdicts disagree with the summary")
        if verbose and (named["passed"].total() != tests["passed"] or named["failed"] != failures
                        or (not suites["skipped"] and
                            any(named[k].total() != tests[k] for k in ("skipped", "todo")))):
            raise ValueError("verbose test verdicts are incomplete")
        other += [line for line in lines[start + len(_LABELS):] if line.strip()]
        return js.result(lines[start:start + len(_LABELS)], seconds, tests, blocks, other, named, exit_code,
                         verbose=verbose)
    except ValueError as exc:
        return {"ok": False, "why": f"Jest: {exc}"}
