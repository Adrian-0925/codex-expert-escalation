"""Conservative adapter for Vitest's default and verbose one-shot reports."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from . import _js_test as js

_RUN = re.compile(r" *RUN +v\d+\.\d+\.\S+ +\S.*")
_LABELS = ("Test Files", "Tests", "Start at", "Duration")
_TOTAL = re.compile(r"(.+) \((\d+)\)")
_ELAPSED = r"\d+(?:\.\d+)?(?:ms|s|m|h)"
_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)(?: \(.+\))?")
_FILE = re.compile(r" ([✓❯×↓]) (.+?) \((\d+) tests?((?: \| [^()]+)*)\)(?: " + _ELAPSED + r")?")
_ROW = re.compile(r"( +)([✓×✕↓□○-]) (.+)")
_GROUP = re.compile(r"( {3,})❯ (.+) \(\d+\)")
_TIMING = re.compile(r" +" + _ELAPSED + r"$")
_BANNER = re.compile(r" *[⎯─-]{3,} Failed (Suites|Tests) (\d+) [⎯─-]{3,} *")
_DIVIDER = re.compile(r" *[⎯─-]{3,}\[(\d+)/(\d+)\][⎯─-]+ *")
_FAIL = re.compile(r" *FAIL +(.+)")
_OUTCOMES = {"✓": "passed", "×": "failed", "✕": "failed", "↓": "skipped", "-": "skipped",
             "□": "todo", "○": "todo"}
_FILE_OUTCOMES = {"✓": "passed", "❯": "failed", "×": "failed", "↓": "skipped"}
_SUITE_SUFFIX = re.compile(r"(.+) \[ (.+) \]")


def detect(argv: list[str], cwd: Path | None = None) -> bool:
    return js.detect_runner("vitest", argv, cwd)


def _counts(text: str, allowed: set[str]) -> Counter:
    if text == "no tests":
        return Counter()
    total = _TOTAL.fullmatch(text)
    if total is None:
        raise ValueError("missing summary total")
    counts = js.count_items(total[1].split(" | "), allowed)
    if counts.total() != int(total[2]):
        raise ValueError("summary totals disagree")
    return counts


def _summary(lines: list[str]) -> tuple[int, int, Counter, Counter, float]:
    matches = [(i, label, line.strip().removeprefix(label).strip()) for i, line in enumerate(lines)
               for label in _LABELS if line.strip().startswith(label + "  ")]
    labels = [label for _, label, _ in matches]
    if labels not in (list(_LABELS), ["Test Files", "Tests", "Duration"]):
        raise ValueError("no single final file, test and duration summary")
    start, end = matches[0][0], matches[-1][0] + 1
    if end - start != len(matches):
        raise ValueError("summary lines are out of order")
    files = _counts(matches[0][2], set(_FILE_OUTCOMES.values()))
    tests = _counts(matches[1][2], set(js.named_outcomes()))
    duration = _DURATION.fullmatch(matches[-1][2])
    if not duration or ("Start at" in labels and not re.fullmatch(r"\d{2}:\d{2}:\d{2}", matches[2][2])):
        raise ValueError("unrecognised start time or duration")
    seconds = float(duration[1]) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[duration[2]]
    return start, end, files, tests, seconds


def _target(target: str, *, suite: bool) -> tuple[str, str]:
    if suite and (match := _SUITE_SUFFIX.fullmatch(target)):
        target = match[1]
    path, sep, title = target.partition(" > ")
    path = js.file_id(path)
    if not path or (not suite and (not sep or not title.strip())):
        raise ValueError("failure has no file or full test name")
    return path, js.test_id(path, title) if sep else path


def _failures(lines: list[str]) -> tuple[Counter, dict[str, Counter], list[dict], list[str]]:
    banners = [(i, match) for i, line in enumerate(lines) if (match := _BANNER.fullmatch(line))]
    body_at = banners[0][0] if banners else len(lines)
    progress = lines[:body_at]
    if any(_FAIL.fullmatch(line) or _DIVIDER.fullmatch(line) for line in progress):
        raise ValueError("failure detail has no section")
    declared, failed_by_file, blocks = Counter(), {}, []
    dividers = []
    for (start, banner), (end, _) in zip(banners, banners[1:] + [(len(lines), None)]):
        kind = "ERROR" if banner[1] == "Suites" else "FAIL"
        if kind in declared or not int(banner[2]):
            raise ValueError("empty or repeated failure section")
        declared[kind] = int(banner[2])
        index = start + 1
        targets = set()
        while index < end:
            if not lines[index].strip():
                index += 1
                continue
            head = index
            group = []
            # Vitest lists several titles before the detail when they share the same error.
            while index < end and (match := _FAIL.fullmatch(lines[index])):
                group.append(_target(match[1], suite=kind == "ERROR"))
                index += 1
            body = index
            while index < end and not _DIVIDER.fullmatch(lines[index]):
                if _FAIL.fullmatch(lines[index]):
                    raise ValueError("failure block is missing its divider")
                index += 1
            if not group or index == end:
                raise ValueError("missing failure header or closing divider")
            close = _DIVIDER.fullmatch(lines[index])
            dividers.append((int(close[1]), int(close[2])))
            for path, target in group:
                if target in targets:
                    raise ValueError("ambiguous repeated failure id")
                targets.add(target)
                failed_by_file.setdefault(path, Counter())[kind] += 1
                blocks.append(js.failure(kind, target, lines[head:index + 1], lines[body:index]))
            index += 1
        if len(targets) != declared[kind]:
            raise ValueError("failure section count disagrees with its blocks")
    if dividers != [(i, len(dividers)) for i in range(1, len(dividers) + 1)]:
        raise ValueError("failure dividers are inconsistent")
    return declared, failed_by_file, blocks, progress


def _progress(lines: list[str], files: Counter, tests: Counter, failures: dict[str, Counter],
              named: dict[str, Counter]) -> tuple[list[str], bool]:
    other, file_states, listed = [], Counter(), Counter()
    reported: dict[str, Counter] = {}
    names_by_file: dict[str, Counter] = {}
    current = None
    scopes: dict[int, str] = {}
    flat = False
    for line in lines:
        if (match := _FILE.fullmatch(line)) and " > " not in match[2]:
            mark, path, total, extras = match.groups()
            path = js.file_id(path)
            state = _FILE_OUTCOMES[mark]
            counts = js.count_items(extras.split(" | ")[1:], set(named) - {"passed"})
            counts["passed"] = int(total) - counts.total()
            observed = failures.get(path, Counter())
            if (path in reported or counts["passed"] < 0 or counts["failed"] != observed["FAIL"]
                    or bool(observed) != (state == "failed")
                    or (state != "failed" and (state == "passed") != bool(counts["passed"] + counts["expected fail"]))):
                raise ValueError("file progress disagrees with its test outcomes")
            reported[path] = counts
            file_states[state] += 1
            listed.update(counts)
            current, scopes = path, {}
        elif current and (match := _GROUP.fullmatch(line)):
            depth = len(match[1])
            scopes = {level: title for level, title in scopes.items() if level < depth}
            scopes[depth] = match[2]
        elif (match := _ROW.fullmatch(line)) and (current or " > " in match[3]):
            depth, mark, title = match.groups()
            outcome = _OUTCOMES[mark]
            if outcome in ("passed", "failed"):
                title = _TIMING.sub("", title)
            if len(depth) == 1:
                if " > " not in title:
                    raise ValueError("verbose test has no file")
                path, target = _target(title, suite=False)
                flat = True
                current = None
            elif current:
                scopes = {level: name for level, name in scopes.items() if level < len(depth)}
                if list(scopes) != list(range(3, len(depth), 2)):
                    raise ValueError("incomplete compact title chain")
                path = current
                target = js.test_id(path, " > ".join([*scopes.values(), title]))
            else:
                raise ValueError("orphaned test progress")
            named[outcome][target] += 1
            names_by_file.setdefault(path, Counter())[outcome] += 1
        elif line.strip() and not _RUN.fullmatch(line):
            other.append(line)
            if not line.startswith("   → "):
                current, scopes = None, {}
    if (file_states - files or listed - tests or (file_states == files and listed != tests)
            or any(names_by_file.get(path, Counter()) - counts for path, counts in reported.items())
            or any(ids.total() > tests[outcome] for outcome, ids in named.items())):
        raise ValueError("progress counts disagree with the summary")
    # The flat reporter lists every test. Compact or agent output can show just failing files.
    if flat:
        outcomes = Counter(failed=len(failures))
        for path, counts in names_by_file.items():
            if path not in failures:
                outcome = "passed" if counts["passed"] or counts["expected fail"] else "skipped"
                outcomes[outcome] += 1
        if outcomes != files or any(ids.total() != tests[outcome] for outcome, ids in named.items()):
            raise ValueError("verbose file or test counts disagree with the summary")
    return other, flat


def parse(text: str, exit_code: int | None) -> dict:
    try:
        lines = js.lines_of(text)
        start, end, files, tests, seconds = _summary(lines)
        headers = [i for i, line in enumerate(lines) if _RUN.fullmatch(line)]
        if len(headers) != 1 or headers[0] >= start or any(
            line.strip().startswith(("DEV  v", "RERUN ", "Waiting for file changes", "Unhandled Errors",
                                     "PASS  Waiting", "FAIL  Tests failed. Watching"))
            or re.match(r" *[⎯─-]{3,} (?:Unhandled|Async Leaks)", line) for line in lines
        ):
            raise ValueError("watch output, unhandled errors or no single run header")
        # Vitest prints snapshot activity immediately above its file and test totals.
        if start > 0 and lines[start - 1].strip().startswith("Snapshots  "):
            start -= 1
        declared, failed_by_file, blocks, progress = _failures(lines[:start])
        if (declared["FAIL"] != tests["failed"] or len(failed_by_file) != files["failed"]
                or files["passed"] > tests["passed"] + tests["todo"] + tests["expected fail"]):
            raise ValueError("failure blocks or file outcomes disagree with the summary")
        named = js.named_outcomes()
        other, verbose = _progress(progress, files, tests, failed_by_file, named)
        failed = Counter(block["test_id"] for block in blocks if block["kind"] == "FAIL")
        if named["failed"] - failed or (verbose and named["failed"] != failed):
            raise ValueError("named failures disagree with their blocks")
        other += [line for line in lines[end:] if line.strip()]
        return js.result(lines[start:end], seconds, tests, blocks, other, named, exit_code, verbose=verbose)
    except ValueError as exc:
        return {"ok": False, "why": f"Vitest: {exc}"}
