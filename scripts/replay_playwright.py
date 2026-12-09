"""Replay check for the Playwright adapter against real outputs (read-only, aggregate numbers only).

    python -X utf8 scripts/replay_playwright.py [--days 60] [--dir FOLDER]

Sources: shell commands in local Codex session logs whose output contains a Playwright run header,
plus, with --dir, any *.txt files in FOLDER. For each output it checks that the adapter either
passes it through (with a reason) or keeps: every numbered failure header, every "Error:" line,
every distinct non-progress line (warnings, logs), and the end summary; and that the view is not
longer than the raw text. Prints counts only, never the outputs themselves.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import playwright_adapter as pw  # noqa: E402
from relay import runs  # noqa: E402
from relay.config import codex_home  # noqa: E402


def from_sessions(days: int):
    cutoff = time.time() - days * 86400
    for f in (codex_home() / "sessions").rglob("rollout-*.jsonl"):
        if f.stat().st_mtime < cutoff:
            continue
        for line in f.open(encoding="utf-8", errors="replace"):
            if '"CommandExecution"' not in line or "Running " not in line:
                continue
            try:
                it = json.loads(line)["payload"]["item"]
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
            out = it.get("aggregated_output") or ""
            if pw._RUNNING.search(pw.ANSI.sub("", out)):
                yield out, it.get("exit_code")


def must_keep(raw: str) -> list[str]:
    t = pw.ANSI.sub("", raw.replace("\r\n", "\n"))
    keep = []
    for l in t.split("\n"):
        s = l.rstrip()
        if not s.strip() or pw._LIST.match(s) and pw._LIST.match(s).group(1) in ("ok", "✓", "-") \
                or pw._PROGRESS.match(s) or pw._RUNNING.match(s):
            continue
        keep.append(s.strip())
    return keep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--dir")
    a = ap.parse_args()
    sources = list(from_sessions(a.days))
    if a.dir:
        sources += [(p.read_text(encoding="utf-8", errors="replace"), None) for p in sorted(Path(a.dir).glob("*.txt"))]
    n = parsed = gaps = longer = 0
    why = Counter()
    raw_b = shown_b = 0
    for raw, code in sources:
        n += 1
        r = pw.parse(raw, code)
        if not r["ok"]:
            why[r["why"][:70]] += 1
            continue
        parsed += 1
        meta = {"run_id": "replay", "started_at": "-", "command": ["playwright", "test"], "exit_code": code,
                "status": "completed", "seconds": 0, "code_version": {"id": "-"}, "adapter": "playwright",
                "log_saved": False, "raw_text": raw, "raw_bytes": len(raw.encode("utf-8"))}
        view = runs.render(meta, r)
        raw_b += meta["raw_bytes"]
        shown_b += len(view.encode("utf-8"))
        if len(view.encode("utf-8")) > meta["raw_bytes"] + 400:
            longer += 1
        if [k for k in must_keep(raw) if k not in view]:
            gaps += 1
    print(json.dumps({"playwright_outputs": n, "parsed": parsed, "passed_through": n - parsed,
                      "passthrough_reasons": dict(why), "retention_gaps": gaps, "view_longer_than_raw": longer,
                      "raw_bytes_parsed": raw_b, "shown_bytes_parsed": shown_b}, indent=2, ensure_ascii=False))
    return 1 if gaps or longer else 0


if __name__ == "__main__":
    sys.exit(main())
