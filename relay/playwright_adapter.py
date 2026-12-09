"""Adapter for Playwright Test output (`playwright test`, or an npm script that runs it).

Written from Playwright's documented `list` and `line` reporter formats and checked against real
outputs in local Codex session logs; no Playwright code is used. Same rules as the unittest
adapter:

- every numbered failure block ("  1) [project] > file:line:col > title") is kept whole, with its
  error, code frame, stack, attachments and retries;
- the end summary (failed / flaky / skipped / did not run / interrupted / passed) and the list of
  failed tests under it are kept;
- lines whose information the counts already hold are left out: passing ("ok"/"✓") and skipped
  list lines, and the line reporter's "[k/N]" progress lines;
- identical warning lines repeated by every worker are shown once with a count;
- everything else is kept verbatim;
- several runs in one output, an unknown shape, or counts that do not reconcile: ok=False, so the
  caller shows the raw text.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_RUNNING = re.compile(r"^Running (\d+) tests? using (\d+) workers?", re.M)
_SUMMARY = re.compile(r"^\s{2}(\d+) (passed|failed|flaky|skipped|did not run|interrupted)\b(?: \(([^)]*)\))?\s*$")
# A test target: optional "[project] › ", then "file:line:col › title".
_TARGET = r"(?:\[[^\]]+\] › )?[^\s:][^:]*:\d+:\d+ › .*?"
_LIST = re.compile(r"^\s{2,4}(ok|✓|x|✘|-|°)\s+(\d+) (" + _TARGET + r")(?: \(([\d.]+m?s|[\d.]+m)\))?\s*$")
_PROGRESS = re.compile(r"^\[\d+/\d+\] (" + _TARGET + r")\s*$")
_FAIL_HEAD = re.compile(r"^\s{2}(\d+)\) (" + _TARGET + r")\s*[─-]*\s*$")
_TEST = re.compile(r"^(?:\[(?P<project>[^\]]+)\] › )?(?P<file>[^:]+):\d+:\d+ › (?P<title>.*)$")


def _scripts(cwd: Path) -> dict:
    try:
        return json.loads((cwd / "package.json").read_text(encoding="utf-8")).get("scripts") or {}
    except (OSError, json.JSONDecodeError, AttributeError):
        return {}


def detect(argv: list[str], cwd: Path | None = None) -> bool:
    """`playwright test ...` (any launcher), or `npm|pnpm|yarn run <script>` whose script runs it."""
    low = [a.lower() for a in argv]
    names = [Path(a).name for a in low]
    for i, n in enumerate(names[:-1]):
        if n in ("playwright", "playwright.cmd") and low[i + 1] == "test":
            return True
    if names and names[0].split(".")[0] in ("npm", "pnpm", "yarn") and cwd is not None:
        rest = [a for a in argv[1:] if not a.startswith("-")]
        script = rest[1] if rest and rest[0] == "run" and len(rest) > 1 else (rest[0] if rest and rest[0] == "test" else None)
        cmd = _scripts(cwd).get(script or "", "")
        return bool(re.search(r"\bplaywright\s+test\b", cmd))
    return False


def _test_id(target: str) -> tuple[str, str]:
    """Stable identity without line:col (lines move as code is edited)."""
    m = _TEST.match(target.strip())
    if not m:
        return target.strip(), ""
    proj = f"[{m.group('project')}] " if m.group("project") else ""
    return f"{proj}{m.group('file').replace(chr(92), '/')} › {m.group('title').strip()}", m.group("file")


def parse(text: str, exit_code: int | None) -> dict:
    text = ANSI.sub("", text.replace("\r\n", "\n"))
    runs = _RUNNING.findall(text)
    if len(runs) != 1:
        return {"ok": False, "why": "no single 'Running N tests using M workers' header (not one Playwright run)"}
    total = int(runs[0][0])
    lines = text.split("\n")
    counts = {"passed": 0, "failed": 0, "flaky": 0, "skipped": 0, "did not run": 0, "interrupted": 0}
    summary_at = None
    duration = None
    for i, l in enumerate(lines):
        m = _SUMMARY.match(l)
        if m:
            counts[m.group(2)] = int(m.group(1))
            summary_at = i if summary_at is None else summary_at
            if m.group(2) == "passed" and m.group(3):
                duration = m.group(3)
    if summary_at is None:
        return {"ok": False, "why": "no end summary ('N passed' / 'N failed')"}
    # Failure blocks: from each numbered header to the next header, a list/progress line, or the summary.
    blocks, i = [], 0
    while i < summary_at:
        m = _FAIL_HEAD.match(lines[i])
        if not m:
            i += 1
            continue
        j = i + 1
        while j < summary_at and not (_FAIL_HEAD.match(lines[j]) or _LIST.match(lines[j]) or _PROGRESS.match(lines[j])):
            j += 1
        body = "\n".join(lines[i + 1:j]).strip("\n")
        err = next((b.strip() for b in body.split("\n") if re.match(r"^\s*(Error|TimeoutError|\w+Error):", b)), "")
        tid, _ = _test_id(m.group(2))
        blocks.append({"kind": "FAIL", "number": int(m.group(1)), "test": m.group(2).strip(), "test_id": tid,
                       "exception": err.split(":", 1)[0] if err else "", "message": err,
                       "text": "\n".join(lines[i:j]).rstrip()})
        i = j
    failed_listed = []
    k = summary_at
    while k < len(lines):
        m = _SUMMARY.match(lines[k])
        if m and m.group(2) in ("failed", "flaky", "interrupted"):
            k += 1
            while k < len(lines) and (not lines[k].strip() or (lines[k].startswith("    ") and "›" in lines[k])):
                if lines[k].strip():  # some outputs put blank lines around the list
                    failed_listed.append((m.group(2), lines[k].strip()))
                k += 1
            continue
        k += 1
    n_failed_listed = sum(1 for kind, _ in failed_listed if kind == "failed")
    if counts["failed"] and n_failed_listed != counts["failed"]:
        return {"ok": False, "why": f"summary says {counts['failed']} failed but lists {n_failed_listed}"}
    numbers = {b["number"] for b in blocks}
    if (counts["failed"] or counts["flaky"]) and not blocks:
        return {"ok": False, "why": "failures counted but no failure blocks found"}
    if counts["failed"] + counts["flaky"] and len(numbers) < counts["failed"]:
        return {"ok": False, "why": f"{len(numbers)} numbered failure(s) for {counts['failed']} failed test(s)"}
    accounted = sum(counts.values())
    if accounted and accounted != total and not counts["interrupted"]:
        return {"ok": False, "why": f"counts add up to {accounted}, header says {total} tests"}
    # Lines to keep verbatim: everything except list/progress lines and failure blocks (shown separately)
    # and the summary; repeated identical warnings are folded with a count.
    passed_ids, skipped = [], []
    other, seen = [], Counter()
    block_lines = set()
    i = 0
    while i < summary_at:
        if _FAIL_HEAD.match(lines[i]):
            j = i + 1
            while j < summary_at and not (_FAIL_HEAD.match(lines[j]) or _LIST.match(lines[j]) or _PROGRESS.match(lines[j])):
                j += 1
            block_lines.update(range(i, j))
            i = j
            continue
        i += 1
    for i, l in enumerate(lines[:summary_at]):
        if i in block_lines:
            continue
        m = _LIST.match(l)
        if m:
            status, target = m.group(1), m.group(3)
            if status in ("ok", "✓"):
                passed_ids.append(_test_id(target)[0])
            elif status == "-":
                skipped.append({"test": target.strip(), "test_id": _test_id(target)[0], "reason": ""})
            else:
                other.append(l.rstrip())  # a failing list line: keep (its block follows)
            continue
        if _PROGRESS.match(l) or _RUNNING.match(l) or not l.strip():
            continue
        seen[l.rstrip()] += 1
        if seen[l.rstrip()] == 1:
            other.append(l.rstrip())
    other = [f"{l}   [x{seen[l]}]" if seen.get(l, 0) > 1 else l for l in other]
    summary = "\n".join(l.rstrip() for l in lines[summary_at:] if l.strip())
    status = "passed" if not (counts["failed"] or counts["interrupted"]) else "failed"
    if exit_code not in (None, 0) and status == "passed":
        status = "failed_exit_code"
    return {
        "ok": True, "status": status,
        "summary_line": summary,
        "ran": total, "seconds": duration,
        "counts": {k: v for k, v in counts.items() if v},
        "passed": counts["passed"], "failures": counts["failed"], "errors": 0, "skipped": counts["skipped"],
        "expected_failures": 0, "unexpected_successes": 0,
        "failures_detail": blocks, "skipped_detail": skipped,
        "warnings": [l for l in other if "Warning" in l],
        "other_output": other,
        "verbose": bool(passed_ids),
        "passed_test_ids": sorted(set(passed_ids)),
        "seen_test_ids": sorted(set(passed_ids) | {b["test_id"] for b in blocks}),
    }
