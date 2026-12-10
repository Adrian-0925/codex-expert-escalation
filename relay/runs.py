"""Run a test or build command in full, keep the raw log, return a structured view.

Every run gets its own directory .relay/runs/<run_id>/ with:
  raw.log      exactly the bytes the command wrote (stdout and stderr interleaved)
  meta.json    command, cwd, times, exit code, code version, sizes, adapter outcome
  result.json  the adapter's structured result (only when parsing succeeded)

Nothing is ever overwritten, so an old result cannot stand in for a new run. When the output is
not in a known format, cannot be parsed, or the log cannot be saved, the caller gets the raw
output unchanged.
"""

from __future__ import annotations

import hashlib
import json
import locale
import re
import secrets
import shlex
import subprocess
import sys
import time
from pathlib import Path

from . import jest_adapter, playwright_adapter, pytest_adapter, unittest_adapter, vitest_adapter
from . import workspace as wsmod
from .state import atomic_write, now

ADAPTERS = {"unittest": unittest_adapter, "playwright": playwright_adapter, "pytest": pytest_adapter,
            "jest": jest_adapter, "vitest": vitest_adapter}
EST_BYTES_PER_TOKEN = 4  # rough estimate for mixed code/English text; always labelled as an estimate


def runs_dir(ws: Path) -> Path:
    return ws / ".relay" / "runs"


def new_run_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def code_version(ws: Path) -> dict:
    """HEAD plus a hash of every changed/untracked file's content (excluding .relay)."""
    head = ""
    if wsmod.is_git(ws):
        _, head = wsmod._git(ws, "rev-parse", "HEAD")
        head = head.strip()
    fp = wsmod.fingerprint(ws)
    h = hashlib.sha1(json.dumps(sorted(fp.items())).encode("utf-8")).hexdigest()
    return {"head": head[:12] or None, "worktree": h[:12], "changed_files": len(fp),
            "id": f"{(head[:7] or 'nogit')}+{h[:7]}"}


def decode(raw: bytes) -> tuple[str, str]:
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        # getencoding() is the real ANSI code page even when Python runs in UTF-8 mode (-X utf8).
        enc = (locale.getencoding() if hasattr(locale, "getencoding") else locale.getpreferredencoding(False)) or "utf-8"
        return raw.decode(enc, errors="replace"), enc + " (fallback, undecodable bytes replaced)"


def adapter_for(argv: list[str], cwd: Path | None = None) -> str | None:
    # pytest's own -m flag selects markers, so identify it before checking Python's -m unittest.
    for name in ("pytest", "jest", "vitest"):
        if ADAPTERS[name].detect(argv, cwd):
            return name
    if unittest_adapter.detect(argv):
        return "unittest"
    if playwright_adapter.detect(argv, cwd):
        return "playwright"
    return None


def resolve(argv: list[str]) -> list[str]:
    """Find Windows launchers that CreateProcess cannot resolve by their shell command names."""
    import shutil
    if sys.platform == "win32" and argv:
        command = Path(argv[0])
        # CreateProcess sees .test as an extension and does not try py.test.exe.
        candidate = argv[0] + ".exe" if command.name.lower() == "py.test" else argv[0]
        if candidate != argv[0] or not command.suffix:
            found = shutil.which(candidate)
            if found:
                return [found, *argv[1:]]
    return argv


def execute(ws: Path, argv: list[str], cwd: Path | None = None, timeout: float | None = None,
            task_id: str | None = None, step: str | None = None) -> dict:
    """Run argv to completion in cwd (default: the workspace); the log goes under the workspace.
    Returns meta; meta['raw_text'] is set only in passthrough mode (log not saved)."""
    run_id = new_run_id()
    cwd = cwd or ws
    meta = {"run_id": run_id, "started_at": now(), "command": argv, "cwd": str(cwd), "task_id": task_id,
            "step": step, "adapter": adapter_for(argv, cwd), "code_version": code_version(ws)}
    rdir = runs_dir(ws) / run_id
    t0 = time.monotonic()
    try:
        rdir.mkdir(parents=True, exist_ok=False)
        log = (rdir / "raw.log").open("wb")
    except OSError as exc:
        meta["log_saved"] = False
        meta["log_error"] = str(exc)
        log = None
    status = "completed"
    try:
        proc = subprocess.Popen(resolve(argv), cwd=str(cwd), stdin=subprocess.DEVNULL,
                                stdout=log if log else subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
            status = "timeout"
        except KeyboardInterrupt:
            proc.kill()
            out, _ = proc.communicate()
            status = "interrupted"
        meta["exit_code"] = proc.returncode
    except OSError as exc:
        status, out = "could_not_start", f"could not start {argv[0]!r}: {exc}\n".encode()
        meta["exit_code"] = None
        if log:
            log.write(out)
    finally:
        if log:
            log.close()
    meta["status"] = status
    meta["seconds"] = round(time.monotonic() - t0, 3)
    meta["finished_at"] = now()
    if log:
        meta["log_saved"] = True
        meta["raw_log"] = str(rdir / "raw.log")
        raw = (rdir / "raw.log").read_bytes()
    else:
        raw = out or b""
        meta["raw_text"] = decode(raw)[0]
    meta["raw_bytes"] = len(raw)
    meta["raw_lines"] = raw.count(b"\n") + (1 if raw and not raw.endswith(b"\n") else 0)
    if log:
        atomic_write(rdir / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    return meta


def analyse(ws: Path, meta: dict) -> dict | None:
    """Run the adapter on a saved log. None (= pass the raw text through) if it does not apply or fails."""
    if not meta.get("log_saved") or meta.get("status") != "completed" or not meta.get("adapter"):
        meta["parse"] = {"ok": False, "why": ("log not saved" if not meta.get("log_saved") else
                                             f"run {meta.get('status')}" if meta.get("status") != "completed" else
                                             "no adapter for this command")}
        return None
    text, enc = decode(Path(meta["raw_log"]).read_bytes())
    meta["encoding"] = enc
    try:
        parsed = ADAPTERS[meta["adapter"]].parse(text, meta.get("exit_code"))
    except Exception as exc:  # noqa: BLE001 - a parser bug must never hide the output
        parsed = {"ok": False, "why": f"adapter error: {exc!r}"}
    meta["parse"] = {"ok": parsed.get("ok", False), "why": parsed.get("why")}
    rdir = Path(meta["raw_log"]).parent
    if parsed.get("ok"):
        atomic_write(rdir / "result.json", json.dumps(parsed, ensure_ascii=False, indent=2))
    atomic_write(rdir / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    return parsed if parsed.get("ok") else None


# --------------------------------------------------------------------------- rendering

def _cmd(argv: list[str]) -> str:
    return subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)


def render(meta: dict, parsed: dict | None, extra: list[str] | None = None) -> str:
    """Text shown to the thread. Falls back to the full raw output whenever the structured view
    would not be trustworthy or would not be shorter."""
    head = (f"[orchestrator run {meta['run_id']} | {meta.get('adapter') or 'no adapter'} | "
            f"exit {meta.get('exit_code')} | {meta.get('status')} | started {meta['started_at']} | "
            f"{meta.get('seconds')}s | code {meta['code_version']['id']}]")
    cmdline = f"command: {_cmd(meta['command'])}"
    if parsed is None:
        raw = meta.get("raw_text")
        if raw is None:
            raw, _ = decode(Path(meta["raw_log"]).read_bytes())
        why = (meta.get("parse") or {}).get("why") or "passthrough"
        return "\n".join([head, cmdline, f"(raw output passed through unchanged: {why})", raw.rstrip("\n"),
                          *(extra or []), _footer(meta)])
    p = parsed
    if "counts" in p:  # Playwright: counts by outcome, summary block shown verbatim at the end
        counts = ", ".join(f"{v} {k}" for k, v in p["counts"].items())
        lines = [head, cmdline, f"result: ran {p['ran']}: {counts}" + (f" ({p['seconds']})" if p.get("seconds") else "")]
    else:
        lines = [head, cmdline,
                 f"result: {p['summary_line']}  ->  ran {p['ran']}, passed {p['passed']}, failures {p['failures']}, "
                 f"errors {p['errors']}, skipped {p['skipped']}, expected failures {p['expected_failures']}, "
                 f"unexpected successes {p['unexpected_successes']} ({p['seconds']}s)"]
    for s in p["skipped_detail"]:
        lines.append(f"skipped: {s['test']}: {s['reason']}")
    if p["skipped"] and not p["skipped_detail"]:
        lines.append(f"skipped: {p['skipped']} (names only in verbose output; run with -v or search the raw log)")
    if p.get("other_output"):
        lines.append(f"other output, verbatim ({len(p['warnings'])} warning(s) among it):")
        lines += p["other_output"]
    for b in p["failures_detail"]:
        lines += ["", b["text"]] if "counts" in p else ["", f"{b['kind']}: {b['test']}", b["text"]]
    if "counts" in p:
        lines += ["", "summary, verbatim:", p["summary_line"]]
    lines += extra or []
    lines.append(_footer(meta))
    text = "\n".join(lines)
    raw_bytes = meta.get("raw_bytes") or 0
    if len(text.encode("utf-8")) >= raw_bytes:
        meta_copy = dict(meta, parse={"ok": False, "why": "structured view would not be shorter than the raw output"})
        return render(meta_copy, None, extra)
    return text


def _footer(meta: dict) -> str:
    if not meta.get("log_saved"):
        return f"(raw log NOT saved: {meta.get('log_error')})"
    return (f"raw log: {meta['raw_log']} ({meta['raw_lines']} lines, {meta['raw_bytes']} bytes). "
            f"Search or expand it with orchestrator_runs (run_id {meta['run_id']}).")


# --------------------------------------------------------------------------- reading back

def _load_meta(ws: Path, run_id: str) -> dict:
    if not re.fullmatch(r"[\w.-]+", run_id or ""):
        raise ValueError("invalid run_id")
    p = runs_dir(ws) / run_id / "meta.json"
    if not p.is_file():
        raise ValueError(f"no such run: {run_id}")
    return json.loads(p.read_text(encoding="utf-8"))


def _lines(ws: Path, run_id: str) -> list[str]:
    text, _ = decode((runs_dir(ws) / run_id / "raw.log").read_bytes())
    return text.replace("\r\n", "\n").split("\n")


def list_runs(ws: Path, limit: int = 10) -> list[dict]:
    d = runs_dir(ws)
    out = []
    for p in sorted(d.glob("*/meta.json"), reverse=True)[:limit]:
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        out.append({k: m.get(k) for k in ("run_id", "started_at", "command", "status", "exit_code", "adapter",
                                          "raw_lines", "raw_bytes", "task_id", "step")}
                   | {"code_version": (m.get("code_version") or {}).get("id"),
                      "parsed": (m.get("parse") or {}).get("ok")})
    return out


def search(ws: Path, run_id: str, query: str, regex: bool = False, context: int = 2,
           max_hits: int = 50) -> dict:
    meta = _load_meta(ws, run_id)
    lines = _lines(ws, run_id)
    pat = re.compile(query if regex else re.escape(query), re.I)
    hits, shown = [], set()
    for i, l in enumerate(lines):
        if pat.search(l):
            hits.append(i)
    blocks = []
    for i in hits[:max_hits]:
        lo, hi = max(0, i - context), min(len(lines), i + context + 1)
        rng = [j for j in range(lo, hi) if j not in shown]
        shown.update(rng)
        if rng:
            blocks.append("\n".join(f"{j + 1:>6}{'>' if j == i else ':'} {lines[j]}" for j in rng))
    return {"run_id": run_id, "started_at": meta["started_at"], "query": query, "matches": len(hits),
            "shown": min(len(hits), max_hits), "total_lines": len(lines), "text": "\n--\n".join(blocks)}


def expand(ws: Path, run_id: str, start: int = 1, count: int = 200) -> dict:
    meta = _load_meta(ws, run_id)
    lines = _lines(ws, run_id)
    start = max(1, start)
    count = max(1, min(count, 2000))
    sel = lines[start - 1: start - 1 + count]
    return {"run_id": run_id, "started_at": meta["started_at"], "start": start, "end": start + len(sel) - 1,
            "total_lines": len(lines), "text": "\n".join(f"{start + k:>6}: {l}" for k, l in enumerate(sel))}


def prune(ws: Path, keep_runs: int = 50, keep_days: float = 14, protect_task: str | None = None) -> list[str]:
    """Delete old raw logs. A run goes only if it is older than keep_days, is not among the newest
    keep_runs and does not belong to protect_task (the active task). Returns the deleted run ids."""
    import shutil
    d = runs_dir(ws)
    if not d.is_dir():
        return []
    cutoff = time.time() - keep_days * 86400
    deleted = []
    for rdir in sorted((p for p in d.iterdir() if p.is_dir()), reverse=True)[keep_runs:]:
        try:
            meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
        if protect_task and meta.get("task_id") == protect_task:
            continue
        if rdir.stat().st_mtime >= cutoff:
            continue
        shutil.rmtree(rdir, ignore_errors=True)
        deleted.append(rdir.name)
    return deleted


def latest(ws: Path, task_id: str | None = None) -> dict | None:
    for p in sorted(runs_dir(ws).glob("*/meta.json"), reverse=True):
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if task_id is None or m.get("task_id") == task_id:
            return m
    return None
