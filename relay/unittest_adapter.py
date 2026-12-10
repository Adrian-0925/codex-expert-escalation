"""Adapter for Python `unittest` output: full raw text in, structured result out.

Written from the documented `unittest` text runner format (CPython 3.11-3.13), not from any
other project's code. It is conservative on purpose:

- every failure and error block is kept whole (traceback, assertion text, captured output);
- counts are cross-checked against the summary line; any mismatch, or a format it does not
  recognise, returns ok=False so the caller passes the raw text through instead;
- passing tests are reduced to a count only when the summary confirms the totals.
"""

from __future__ import annotations

import re

SEP1 = "=" * 70
SEP2 = "-" * 70

_RAN = re.compile(r"^Ran (\d+) tests? in ([\d.]+)s\s*$", re.M)
_RESULT = re.compile(r"^(OK|FAILED|NO TESTS RAN)(?: \((.*)\))?\s*$", re.M)
_BLOCK_HEAD = re.compile(r"^(FAIL|ERROR|UNEXPECTED SUCCESS): (.+)$")
_VERBOSE = re.compile(r"^(?P<name>\S+) \((?P<id>[\w.]+)\)(?: \((?P<sub>.*)\))?(?:\n.*?)?"
                      r" \.\.\. (?P<status>ok|FAIL|ERROR|skipped(?: .*)?|expected failure|unexpected success)\s*$",
                      re.M)
_WARNING = re.compile(r"^(?P<loc>.+?:\d+): (?P<cat>\w*Warning): (?P<msg>.*)$", re.M)
_TEST_ID = re.compile(r"^(?P<name>\S+) \((?P<id>[\w.]+)\)(?: \((?P<sub>.*)\))?$")


def detect(argv: list[str]) -> bool:
    """True for `<python> -m unittest ...` (any interpreter name, any arguments after)."""
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "-m":
            return i + 1 < len(argv) and argv[i + 1] == "unittest"
        if a in ("-X", "-W"):  # interpreter options that take a value
            i += 2
            continue
        if not a.startswith("-"):
            return False  # a script or another program comes first
        i += 1
    return False


def _counts(detail: str | None) -> dict[str, int]:
    out = {"failures": 0, "errors": 0, "skipped": 0, "expected_failures": 0, "unexpected_successes": 0}
    for part in (detail or "").split(","):
        if "=" not in part:
            continue
        k, v = part.strip().split("=", 1)
        k = k.strip().replace(" ", "_")
        if k in out and v.strip().isdigit():
            out[k] = int(v.strip())
    return out


def _blocks(text: str) -> list[dict]:
    """Failure/error blocks between the ===== separators, each kept whole."""
    blocks = []
    parts = text.split("\n" + SEP1 + "\n")
    for part in parts[1:]:
        head, _, body = part.partition("\n" + SEP2 + "\n")
        # The header is "KIND: test (id)", optionally followed by the test's docstring line.
        head_lines = head.strip().split("\n")
        m = _BLOCK_HEAD.match(head_lines[0].strip())
        if not m:
            continue
        if len(head_lines) > 1:
            body = "\n".join(head_lines[1:]) + "\n" + body
        # The last block runs into the final ----- line before "Ran N tests".
        tail = body.rfind("\n" + SEP2 + "\n")
        if tail != -1 and _RAN.search(body[tail:]):
            body = body[:tail]
        kind, target = m.group(1), m.group(2).strip()
        t = _TEST_ID.match(target)
        lines = [l for l in body.rstrip().splitlines() if l.strip()]
        exc = ""
        # The exception line is the last unindented "Name: message" (or bare "Name") line of the traceback.
        for l in reversed(lines):
            if re.match(r"^[A-Za-z_][\w.]*(: |$)", l):
                exc = l.strip()
                break
        blocks.append({
            "kind": kind,
            "test": target,
            "test_id": t.group("id") if t else target,
            "subtest": t.group("sub") if t else None,
            "exception": exc.split(":", 1)[0] if exc else "",
            "message": exc,
            "text": body.rstrip("\n"),
        })
    return blocks


_DROPPABLE = ("ok", "FAIL", "ERROR")  # covered by the counts or by the full failure blocks


def _other_output(text: str, ran, result, verbose_matches) -> list[str]:
    """Every line outside the failure blocks that the counts do not already say: test prints,
    warnings with their source lines, logging, anything after the summary. Kept verbatim. Dropped:
    progress dots, verbose lines of passing/failing/erroring tests, skips (listed separately),
    separators and the summary itself."""
    head_end = text.find("\n" + SEP1 + "\n")
    head = text[: head_end if head_end != -1 and head_end < ran.start() else ran.start()]
    spans = [(m.start(), m.end()) for m in verbose_matches
             if m.group("status").split(" ")[0] in _DROPPABLE or m.group("status").startswith("skipped")]
    kept, pos = [], 0
    for a, b in spans:
        if a >= len(head):
            break
        kept.append(head[pos:a])
        pos = b
    kept.append(head[pos:])
    lines = []
    for l in "".join(kept).split("\n"):
        l = re.sub(r"^[.FEsxu]+(?=\S)", "", l) if re.match(r"^[.FEsxu]+([A-Za-z]:[\\/]|/|\w+Warning)", l) else l
        if l.strip() and not re.fullmatch(r"[.FEsxu]+|-{70}", l.strip()):
            lines.append(l.rstrip())
    tail = text[result.end():]
    lines += [l.rstrip() for l in tail.split("\n") if l.strip()]
    return lines


def parse(text: str, exit_code: int | None) -> dict:
    """Structured result, or {"ok": False, "why": ...} when the output cannot be trusted as unittest output."""
    text = text.replace("\r\n", "\n")
    ran = list(_RAN.finditer(text))
    res = list(_RESULT.finditer(text))
    if len(ran) != 1 or not res:
        return {"ok": False, "why": "no single 'Ran N tests' summary found (not unittest output, or several runs)"}
    result = res[-1]
    if result.start() < ran[0].end():
        return {"ok": False, "why": "summary lines are out of order"}
    total = int(ran[0].group(1))
    counts = _counts(result.group(2))
    blocks = _blocks(text[: ran[0].start()])
    n_fail = sum(1 for b in blocks if b["kind"] == "FAIL")
    n_err = sum(1 for b in blocks if b["kind"] == "ERROR")
    if (n_fail, n_err) != (counts["failures"], counts["errors"]):
        return {"ok": False, "why": f"found {n_fail} FAIL / {n_err} ERROR blocks but the summary says "
                                    f"{counts['failures']} / {counts['errors']}"}
    verdict = result.group(1)
    if verdict == "OK" and (counts["failures"] or counts["errors"]):
        return {"ok": False, "why": "summary says OK but lists failures"}
    verbose_matches = list(_VERBOSE.finditer(text[: ran[0].start()]))
    verbose = [m.groupdict() for m in verbose_matches]
    other = _other_output(text, ran[0], result, verbose_matches)
    skipped = [{"test": f"{v['name']} ({v['id']})", "test_id": v["id"],
                "reason": v["status"][len("skipped"):].strip().strip("'\"")}
               for v in verbose if v["status"].startswith("skipped")]
    passed_ids = sorted({v["id"] for v in verbose if v["status"] == "ok" and not v["sub"]})
    seen_ids = sorted({v["id"] for v in verbose})
    # Warnings printed by the warnings module, outside the failure blocks.
    outside = text.split("\n" + SEP1 + "\n", 1)[0] + "\n" + text[ran[0].start():]
    # A warning can land on the same line as the quiet-mode progress dots ("..F.D:/x.py:3: ..."); drop them.
    warnings = [{"where": re.sub(r"^[.FEsxu]+(?=[A-Za-z]:[\\/]|/)", "", m.group("loc")),
                 "category": m.group("cat"), "message": m.group("msg").strip()}
                for m in _WARNING.finditer(outside)]
    status = {"OK": "passed", "FAILED": "failed", "NO TESTS RAN": "no_tests"}[verdict]
    if status == "passed" and total == 0:
        status = "no_tests"  # Python 3.11 and older print "Ran 0 tests ... OK" (exit 0) instead of NO TESTS RAN
    if exit_code not in (None, 0) and status == "passed":
        status = "failed_exit_code"  # unittest said OK but the process failed: trust the exit code
    passed = total - counts["failures"] - counts["errors"] - counts["skipped"] - counts["expected_failures"] \
        - counts["unexpected_successes"]
    return {
        "ok": True,
        "status": status,
        "summary_line": result.group(0).strip(),
        "ran": total,
        "seconds": float(ran[0].group(2)),
        "passed": max(passed, 0),
        **counts,
        "failures_detail": blocks,
        "skipped_detail": skipped,
        "warnings": warnings,
        "other_output": other,
        "verbose": bool(verbose),
        "passed_test_ids": passed_ids,
        "seen_test_ids": seen_ids,
    }
