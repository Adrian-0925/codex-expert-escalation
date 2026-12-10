"""Conservative adapter for pytest's default, quiet and verbose terminal output."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_PYTHON = re.compile(r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?")
_SECTION = re.compile(r"^={3,} (.+) ={3,}$")
_SUMMARY_RULE = re.compile(r"=+ (.+) =+")
_SUMMARY = re.compile(r"(.+?) in (\d+(?:\.\d+)?)s(?: \(\d+:\d{2}:\d{2}\))?")
_COUNT = re.compile(r"(\d+) (passed|failed|skipped|xfailed|xpassed|errors?|warnings?|deselected"
                    r"|subtests (?:passed|failed|skipped))")
_COLLECTED = re.compile(r"(?:collecting \.\.\. )?collected (\d+) items?(.*)")
_COLLECTION_COUNT = re.compile(r"(\d+) (errors?|skipped|deselected|selected)")
_COLLECTION_STOP = re.compile(r"!+ Interrupted: (\d+) errors? during collection !+")
_BLOCK = re.compile(r"^_{3,} (.+) _{3,}$")
_ERROR = re.compile(r"ERROR (?:(collecting) (.+)|at (setup|teardown) of (.+))")
_PERCENT = r"[ \t]+\[\s*\d{1,3}%\]"
_DOTS = re.compile(r"(?:\S.*\.\w+[ \t]+)?([.FEsxXuy-]+)(?:" + _PERCENT + r")?")
_VERBOSE = re.compile(r"(.+?::.+?) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)"
                      r"(?: \((.*)\))?(?:" + _PERCENT + r")?")
_SUBTEST_VERBOSE = re.compile(r"(.+?::.+?) (SUBFAILED|SUBPASSED|SUBSKIPPED|SUBXFAIL)([\[(].*?)"
                              r"(?:" + _PERCENT + r")?")
_SUBTEST_DESCRIPTION = re.compile(r"(?:\[.*\](?: \(.*\))?|\(.*\))")
_FAILED_SUBTESTS = re.compile(r"contains (\d+) failed subtests?")
_WARNING = re.compile(r"\s+(.+?:\d+): ([\w.]*Warning): (.*)")
_EXCEPTION = re.compile(r"[A-Za-z_][\w.]*(?:: .*)?")
_TRACEBACK_END = re.compile(r"\S.*?:\d+: ([\w.]+)")
_PARENT_OUTCOMES = {".": "passed", "F": "failed", "E": "error", "s": "skipped", "x": "xfailed", "X": "xpassed"}
_OUTCOMES = {**_PARENT_OUTCOMES, "u": "subtest dots", "-": "subtests skipped", "y": "subtests xfailed"}
_VERDICTS = {"PASSED": "passed", "FAILED": "failed", "ERROR": "error", "SKIPPED": "skipped",
             "XFAIL": "xfailed", "XPASS": "xpassed"}
_KEPT_SECTIONS = {"PASSES", "XPASSES", "XFAILURES", "short test summary info"}
_SECTIONS = _KEPT_SECTIONS | {"FAILURES", "ERRORS", "warnings summary"}


def _basename(command: str) -> str:
    return command.replace("\\", "/").rsplit("/", 1)[-1].lower()


def detect(argv: list[str], cwd: Path | None = None) -> bool:
    """Direct pytest entry points or Python's pytest module, optionally under uv or Poetry."""
    if len(argv) > 1 and _basename(argv[0]) in ("uv", "uv.exe", "poetry", "poetry.exe") and argv[1] == "run":
        argv = argv[2:]
        if argv and argv[0] == "--":
            argv = argv[1:]
    if not argv:
        return False
    name = _basename(argv[0])
    if name in ("pytest", "pytest.exe", "py.test", "py.test.exe"):
        return True
    if not _PYTHON.fullmatch(name):
        return False
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg == "-m":
            return i + 1 < len(argv) and argv[i + 1] == "pytest"
        if not arg.startswith("-") or arg == "--" or arg.startswith("-c"):
            return False
        i += 2 if arg in ("-W", "-X", "--check-hash-based-pycs") else 1
    return False


def _summary(line: str) -> tuple[Counter, float] | None:
    section = _SUMMARY_RULE.fullmatch(line)
    match = _SUMMARY.fullmatch(section[1] if section else line)
    if not match:
        return None
    counts = Counter()
    if match[1] != "no tests ran":
        for part in match[1].split(", "):
            count = _COUNT.fullmatch(part)
            if not count:
                return None
            label = {"errors": "error", "warnings": "warning"}.get(count[2], count[2])
            if label in counts or not int(count[1]):
                return None
            counts[label] = int(count[1])
    return counts, float(match[2])


def _node_id(target: str) -> str:
    path, sep, test = target.partition("::")
    return path.replace("\\", "/") + sep + test


def _target(report: str, title: str, collecting: bool) -> tuple[str, str] | None:
    """Match the block heading to the short report, whose node id can itself contain ' - '."""
    if collecting:
        node, tail = _node_id(report[:len(title)]), report[len(title):]
        if node == _node_id(title) and (not tail or tail.startswith(" - ")):
            return node, tail.removeprefix(" - ")
        return None
    path, sep, test = report.partition("::")
    if not path or not sep:
        return None
    for delimiter in re.finditer(r" - |$", test):
        target = test[:delimiter.start()]
        name, bracket, param = target.partition("[")
        label = name.replace("::", ".") + bracket + param
        if label == title:
            return _node_id(path + sep + target), test[delimiter.end():]
        if len(label) >= len(title):
            break
    return None


def _subtest_target(report: str, title: str) -> tuple[tuple[str, str], str] | None:
    """Use the heading to disambiguate the description, which can contain spaces and brackets."""
    matches = []
    for end in re.finditer(r"[)\]](?= )", report):
        description = report[:end.end()]
        suffix = " " + description
        if title.endswith(suffix) and _SUBTEST_DESCRIPTION.fullmatch(description):
            target = _target(report[end.end() + 1:], title.removesuffix(suffix), False)
            if target is not None:
                matches.append((target, description))
    return matches[0] if len(matches) == 1 else None


def _failures(lines: list[str], reports: list[str], kind: str) -> tuple[list[dict], Counter] | None:
    heads = [(i, m[1]) for i, line in enumerate(lines) if (m := _BLOCK.fullmatch(line))]
    first = heads[0][0] if heads else len(lines)
    if len(heads) != len(reports) or any(line.strip() for line in lines[:first]):
        return None
    blocks, phases = [], Counter()
    for i, ((start, title), report) in enumerate(zip(heads, reports)):
        phase = None
        if kind == "ERROR":
            error = _ERROR.fullmatch(title)
            if not error:
                return None
            phase, title = (error[1], error[2]) if error[1] else (error[3], error[4])
            phases[phase] += 1
        subtest = None
        if kind == "FAIL" and report.startswith("SUBFAILED"):
            match = _subtest_target(report[len("SUBFAILED"):], title)
            if match is None:
                return None
            target, subtest = match
        else:
            target = _target(report.split(" ", 1)[1], title, phase == "collecting")
        if target is None:
            return None
        test_id, message = target
        end = heads[i + 1][0] if i + 1 < len(heads) else len(lines)
        body = lines[start:end]
        if not any(body[1:]):
            return None
        exception = ""
        for line in reversed(body[1:]):
            if (match := _TRACEBACK_END.fullmatch(line)):
                exception = match[1]
                break
            if line.startswith("E ") and _EXCEPTION.fullmatch(line[2:].strip()):
                exception = line[2:].strip().split(":", 1)[0]
                break
        if subtest is not None:
            test_id += " " + subtest
        blocks.append({"kind": kind, "test": test_id, "test_id": test_id, "subtest": subtest,
                       "exception": exception, "message": message.strip(), "text": "\n".join(body).rstrip("\n")})
    return blocks, phases


def _warnings(lines: list[str]) -> tuple[list[str], list[dict]]:
    """Pytest groups identical warnings by message but can repeat their test locations."""
    kept, warnings = lines[:1], []
    groups = dict.fromkeys("\n".join(lines[1:]).split("\n\n"))
    for group in groups:
        rows = group.split("\n")
        for i, line in enumerate(rows):
            if match := _WARNING.fullmatch(line):
                warnings.append({"where": match[1], "category": match[2], "message": match[3]})
                # Only fold the pytest location lines, leaving the warning and its source intact.
                rows = list(dict.fromkeys(rows[:i])) + rows[i:]
                break
        kept += rows + [""]
    return kept[:-1], warnings


@dataclass
class _Progress:
    counts: Counter = field(default_factory=Counter)
    seen: list[str] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    other: list[str] = field(default_factory=list)
    subfailed: Counter = field(default_factory=Counter)
    subpassed: Counter = field(default_factory=Counter)
    captured: set[str] = field(default_factory=set)


def _progress(lines: list[str]) -> _Progress:
    progress = _Progress()
    for i, line in enumerate(lines):
        if (match := _SUBTEST_VERBOSE.fullmatch(line.rstrip())) and _SUBTEST_DESCRIPTION.fullmatch(match[3]):
            node, status, description = match.groups()
            parent = _node_id(node)
            if status == "SUBFAILED":
                progress.subfailed[parent, description] += 1
            elif status == "SUBPASSED":
                progress.subpassed[parent, description] += 1
            else:
                # The reason can also contain parentheses. Keep the complete report.
                progress.counts["subtests skipped" if status == "SUBSKIPPED" else "subtests xfailed"] += 1
                progress.other.append(line)
        elif match := _VERBOSE.fullmatch(line.rstrip()):
            node, status, reason = match.groups()
            test_id = _node_id(node)
            progress.counts[_VERDICTS[status]] += 1
            progress.seen.append(test_id)
            # unittest can write the subtest result into captured stdout, leaving
            # just pytest's location prefix on the terminal before the parent report.
            if i and progress.other and lines[i - 1] == progress.other[-1] and lines[i - 1] == node + " ":
                progress.captured.add(test_id)
                progress.other.pop()
            if status == "PASSED":
                progress.passed.append(test_id)
            if status == "SKIPPED":
                progress.skipped.append({"test": test_id, "test_id": test_id, "reason": reason or ""})
            if status in ("XFAIL", "XPASS") and reason:
                progress.other.append(f"{node} {status} ({reason})")
        elif match := _DOTS.fullmatch(line.rstrip()):
            if match[1] != line.rstrip() or match[1].strip("-"):
                progress.counts.update(_OUTCOMES[char] for char in match[1])
            else:
                progress.other.append(line)
        elif line.strip():
            progress.other.append(line)
    return progress


def _reconcile_subtests(progress: _Progress, counts: Counter, failures: list[dict],
                        ran: int) -> tuple[set[str], int, bool] | None:
    reported = Counter((block["test_id"].removesuffix(" " + block["subtest"]), block["subtest"])
                       for block in failures if block["subtest"] is not None)
    if "subtests failed" in counts and counts["subtests failed"] != reported.total():
        return None

    by_parent = Counter()
    for (parent, _), count in reported.items():
        by_parent[parent] += count
    if len(by_parent) > ran:
        return None
    # unittest node ids include a class. Native fixture tests can also be identified
    # by pytest's synthetic parent failure, even when they are methods.
    native_parents = {parent for parent in by_parent if parent.partition("[")[0].count("::") == 1}
    for block in failures:
        parent = block["test_id"]
        if parent in by_parent and (match := _FAILED_SUBTESTS.fullmatch(block["message"])):
            if int(match[1]) != by_parent[parent]:
                return None
            native_parents.add(parent)

    if progress.seen:
        missing_parents = {parent for parent, _ in reported - progress.subfailed}
        captured = progress.captured | (set(progress.passed) - {parent for parent, _ in progress.subfailed})
        can_capture = bool((progress.captured | missing_parents) - native_parents)
        visible_passes = progress.subpassed.total()
        if (progress.counts["subtest dots"] or progress.subfailed - reported
                or not {parent for parent, _ in reported | progress.subpassed} <= set(progress.seen)
                or not missing_parents <= captured - native_parents
                or visible_passes > counts["subtests passed"]
                or (not can_capture and visible_passes != counts["subtests passed"])):
            return None
    else:
        # Compact output uses u for both passes and failures. Captured unittest
        # reports can be absent, while known native fixture failures must be visible.
        can_capture = ran > len(native_parents)
        maximum = reported.total() + counts["subtests passed"]
        minimum = sum(by_parent[parent] for parent in native_parents) if can_capture else maximum
        if (progress.subfailed or progress.subpassed or (not ran and maximum)
                or not minimum <= progress.counts["subtest dots"] <= maximum):
            return None

    subskips = progress.counts["subtests skipped"]
    if "subtests skipped" in counts:
        if subskips > counts["subtests skipped"] or (not can_capture and subskips != counts["subtests skipped"]):
            return None
        return set(by_parent), counts["subtests skipped"], False
    # Pytest 9.2 typically includes subtest skips in the shared skipped total.
    # Collection skips account for the remaining skips unless capture can hide reports.
    captured_skips = can_capture and bool(by_parent or counts["subtests passed"] or subskips or progress.captured)
    if subskips and not ran:
        return None
    return set(by_parent), subskips, captured_skips


def _collection_matches(lines: list[str], counts: Counter, ran: int, stopped: bool,
                        captured_skips: bool) -> bool:
    headers = [m for line in lines if (m := _COLLECTED.fullmatch(line))]
    if len(headers) != 1:
        return not headers  # quiet output omits the collection totals
    total, extras = headers[0].groups()
    selected = int(total) - counts["deselected"]
    if selected < 0 or (not stopped and selected != ran):
        return False
    listed = Counter()
    parts = extras.removeprefix(" / ").split(" / ") if extras else []
    for part in parts:
        match = _COLLECTION_COUNT.fullmatch(part)
        if not match or match[2].removesuffix("s") in listed:
            return False
        listed[match[2].removesuffix("s")] = int(match[1])
    return (all(listed[k] == counts[k] for k in ("error", "deselected"))
            and (listed["skipped"] <= counts["skipped"] if captured_skips else listed["skipped"] == counts["skipped"])
            and listed.get("selected", selected) == selected)


def parse(text: str, exit_code: int | None) -> dict:
    """Return the unittest adapter's result fields, or refuse output that cannot be reconciled."""
    if exit_code == 3:
        return {"ok": False, "why": "pytest internal error"}
    if exit_code == 4:
        return {"ok": False, "why": "pytest usage error"}
    lines = _ANSI.sub("", text.replace("\r\n", "\n")).rstrip("\n").split("\n")
    summary = _summary(lines[-1])
    if not summary or any(_summary(line) for line in lines[:-1]):
        return {"ok": False, "why": "no single final pytest summary"}
    counts, seconds = summary
    failed = counts["failed"] + counts["subtests failed"]
    skipped_count = counts["skipped"] + counts["subtests skipped"]
    sections: dict[str, list[str]] = {"": []}
    section = ""
    collection_stop = None
    session_started = False
    for line in lines[:-1]:
        if line.startswith("INTERNALERROR>"):
            return {"ok": False, "why": "pytest internal error"}
        if line.startswith("!!!"):
            stop = _COLLECTION_STOP.fullmatch(line)
            if not stop or collection_stop is not None:
                return {"ok": False, "why": "pytest run interrupted or stopped early"}
            collection_stop = int(stop[1])
        elif match := _SECTION.fullmatch(line):
            if match[1] == "test session starts":
                if session_started or section:
                    return {"ok": False, "why": "multiple pytest sessions"}
                session_started = True
            else:
                section = match[1]
                if section in sections or section not in _SECTIONS:
                    return {"ok": False, "why": f"unrecognised or repeated pytest section: {section}"}
                sections[section] = []
        sections[section].append(line)

    short = sections.get("short test summary info", [])
    detail = []
    error_phases = Counter()
    for name, kind, count, prefixes in (("ERRORS", "ERROR", counts["error"], ("ERROR ",)),
                                        ("FAILURES", "FAIL", failed, ("FAILED ", "SUBFAILED"))):
        reports = [line for line in short if line.startswith(prefixes)]
        result = _failures(sections.get(name, [])[1:], reports, kind)
        if result is None or len(result[0]) != count:
            return {"ok": False, "why": f"pytest {name} blocks and short summary do not match the final counts"}
        blocks, phases = result
        detail.extend(blocks)
        error_phases.update(phases)

    progress = _progress(sections[""])
    outcomes = progress.counts
    failures = [block for block in detail if block["kind"] == "FAIL"]
    parent_fail_count = sum(block["subtest"] is None for block in failures)
    # Collection errors produce no progress. A teardown error adds a report to an already counted test.
    execution_errors = counts["error"] - error_phases["collecting"]
    ran = sum(outcomes[k] for k in _PARENT_OUTCOMES.values()) - error_phases["teardown"]
    subtests = _reconcile_subtests(progress, counts, failures, ran)
    if subtests is None:
        return {"ok": False, "why": "pytest subtest progress does not match the reported outcomes"}
    failed_parents, subskips, captured_skips = subtests
    collection_skips = skipped_count - outcomes["skipped"] - subskips
    if (outcomes["error"] != execution_errors or collection_skips < 0 or error_phases["teardown"] > ran
            or outcomes["failed"] != parent_fail_count
            or outcomes["xfailed"] + outcomes["subtests xfailed"] != counts["xfailed"]
            or any(outcomes[k] != counts[k] for k in ("passed", "xpassed"))
            or not _collection_matches(sections[""], Counter(error=error_phases["collecting"],
                                                               skipped=collection_skips,
                                                               deselected=counts["deselected"]),
                                       ran, collection_stop is not None, captured_skips)):
        return {"ok": False, "why": "pytest progress or collection does not match the final counts"}
    if collection_stop is not None:
        if not collection_stop or collection_stop != error_phases["collecting"] or ran or exit_code not in (None, 2):
            return {"ok": False, "why": "pytest collection interruption does not match the final counts"}
    elif exit_code == 2 or (exit_code is not None and exit_code < 0):
        return {"ok": False, "why": "pytest run interrupted"}

    summary_passes = [_node_id(line[len("PASSED "):]) for line in short if line.startswith("PASSED ")]
    if summary_passes and (len(summary_passes) != counts["passed"]
                           or (progress.passed and Counter(summary_passes) != Counter(progress.passed))):
        return {"ok": False, "why": "pytest named passes do not match the other counts"}
    subtest_passes = {f"{parent} {description}" for parent, description in progress.subpassed}
    passed = (set(progress.passed or summary_passes) - failed_parents) | subtest_passes
    other = progress.other
    warnings = []
    for name, rows in sections.items():
        if name == "warnings summary":
            rows, warnings = _warnings(rows)
            other += rows
        elif name == "short test summary info":
            other += [line for line in rows if not line.startswith("PASSED ")]
        elif name in _KEPT_SECTIONS:
            other += rows
    status = "failed" if failed or counts["error"] else "passed" if ran else "no_tests"
    if status == "failed" and exit_code in (0, 5):
        return {"ok": False, "why": "pytest failure summary contradicts the exit code"}
    if status == "passed" and exit_code not in (None, 0):
        status = "failed_exit_code"
    return {
        "ok": True, "status": status, "summary_line": lines[-1], "ran": ran, "seconds": seconds,
        "passed": counts["passed"], "failures": failed, "errors": counts["error"],
        "skipped": skipped_count, "expected_failures": counts["xfailed"], "unexpected_successes": counts["xpassed"],
        "failures_detail": detail, "skipped_detail": progress.skipped, "warnings": warnings, "other_output": other,
        "verbose": bool(progress.seen or summary_passes), "passed_test_ids": sorted(passed),
        "seen_test_ids": sorted(set(progress.seen or summary_passes) | subtest_passes | {b["test_id"] for b in detail}),
    }
