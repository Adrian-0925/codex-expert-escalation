"""Replay check for the unittest adapter against real outputs in local Codex session logs (read-only).

    python -X utf8 scripts/replay_check.py [--days 30]

For every shell command in <CODEX_HOME>/sessions/**/rollout-*.jsonl whose command line runs
`-m unittest`, it feeds the recorded output to the adapter and checks, without printing any of
the output itself:

- parsed or passed through (and why);
- counts reconcile with the summary line;
- information retention: every FAIL/ERROR header, every traceback's last line and every
  warning line in the raw text also appears in the structured view;
- the structured view is never longer than the raw text (otherwise the wrapper shows raw).

Prints aggregate numbers only, so the report holds no code or personal data.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import runs, unittest_adapter  # noqa: E402
from relay.config import codex_home  # noqa: E402


def saved_logs(folder: Path):
    """Raw logs kept by the run wrapper (.relay/runs/*/raw.log) with their recorded command."""
    for m in sorted(folder.glob("*/meta.json")):
        meta = json.loads(m.read_text(encoding="utf-8"))
        raw = m.parent / "raw.log"
        if meta.get("adapter") == "unittest" and raw.is_file():
            yield " ".join(meta["command"]), runs.decode(raw.read_bytes())[0], meta.get("exit_code")


def outputs(days: int):
    root = codex_home() / "sessions"
    cutoff = time.time() - days * 86400
    for f in sorted(root.rglob("rollout-*.jsonl")):
        if f.stat().st_mtime < cutoff:
            continue
        for line in f.open(encoding="utf-8", errors="replace"):
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            it = (e.get("payload") or {}).get("item") or {}
            if it.get("type") != "CommandExecution":
                continue
            cmd = " ".join(it.get("command") or [])
            if "-m unittest" in cmd and isinstance(it.get("aggregated_output"), str):
                yield cmd, it["aggregated_output"], it.get("exit_code")


def must_keep(raw: str) -> list[str]:
    keep = re.findall(r"^(?:FAIL|ERROR): .+$", raw, re.M)
    keep += re.findall(r"^\w*Warning: .+$|^.+:\d+: \w*Warning: .+$", raw, re.M)
    for block in raw.split("=" * 70)[1:]:
        lines = [l for l in block.splitlines() if re.match(r"^[A-Za-z_][\w.]*(: |$)", l)]
        if lines:
            keep.append(lines[-1])
    # The quiet-mode progress dots that can precede a warning on the same line carry no information.
    return [re.sub(r"^[.FEsxu]+(?=[A-Za-z]:[\\/]|/)", "", k.strip()) for k in keep]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--logs", help="also replay a .relay/runs folder")
    a = ap.parse_args()
    n = parsed = lost = longer = 0
    why = {}
    raw_bytes = shown_bytes = 0
    import itertools
    sources = [outputs(a.days)] + ([saved_logs(Path(a.logs))] if a.logs else [])
    for cmd, raw, code in itertools.chain(*sources):
        n += 1
        r = unittest_adapter.parse(raw, code)
        meta = {"run_id": "replay", "started_at": "-", "command": cmd.split(), "exit_code": code,
                "status": "completed", "seconds": 0, "code_version": {"id": "-"}, "adapter": "unittest",
                "log_saved": False, "raw_text": raw, "raw_bytes": len(raw.encode("utf-8"))}
        if not r["ok"]:
            why[r["why"][:60]] = why.get(r["why"][:60], 0) + 1
            continue
        parsed += 1
        view = runs.render(meta, r)
        raw_bytes += meta["raw_bytes"]
        shown_bytes += len(view.encode("utf-8"))
        if len(view.encode("utf-8")) > meta["raw_bytes"] + 400:  # header/footer allowance on passthrough
            longer += 1
        missing = [k for k in must_keep(raw.replace("\r\n", "\n")) if k not in view]
        if missing:
            lost += 1
            print("RETENTION GAP:", len(missing), "line(s) missing, e.g. kinds:",
                  sorted({m.split(':', 1)[0][:20] for m in missing})[:5])
    print(json.dumps({"unittest_outputs": n, "parsed": parsed, "passed_through": n - parsed,
                      "passthrough_reasons": why, "retention_gaps": lost, "view_longer_than_raw": longer,
                      "raw_bytes_parsed": raw_bytes, "shown_bytes_parsed": shown_bytes}, indent=2))
    return 1 if lost or longer else 0


if __name__ == "__main__":
    sys.exit(main())
