"""Read-only snapshots of the workspace: git status/diff and file fingerprints."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from .codex_cli import CREATE_NO_WINDOW


def _git(ws: Path, *args: str, timeout: int = 30) -> tuple[int, str]:
    try:
        out = subprocess.run(
            # stdin=DEVNULL: never let children inherit the MCP server's stdin (the JSON-RPC pipe).
            ["git", "-C", str(ws), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
            encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return out.returncode, out.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def is_git(ws: Path) -> bool:
    code, out = _git(ws, "rev-parse", "--is-inside-work-tree")
    return code == 0 and out.strip() == "true"


def _is_noise(p: str) -> bool:
    """Our own records and Python bytecode, which running the tests writes when it is not gitignored."""
    p = p.replace("\\", "/")
    return p.startswith(".relay/") or "__pycache__/" in f"/{p}" or p.endswith((".pyc", ".pyo"))


def changed_paths(ws: Path) -> list[str]:
    """Tracked-but-modified and untracked files (relative paths), excluding .relay/ and Python bytecode."""
    if not is_git(ws):
        return []
    code, out = _git(ws, "status", "--porcelain=v1", "-uall")
    paths = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        p = line[3:]
        if " -> " in p:
            p = p.split(" -> ", 1)[1]
        p = p.strip().strip('"')
        if not _is_noise(p):
            paths.append(p)
    return paths


def fingerprint(ws: Path, extra: list[str] | None = None) -> dict[str, str]:
    """Content hashes of changed files plus any explicitly listed files."""
    fp: dict[str, str] = {}
    for rel in set(changed_paths(ws)) | set(extra or []):
        p = ws / rel
        try:
            fp[rel.replace("\\", "/")] = hashlib.sha1(p.read_bytes()).hexdigest()
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            fp[rel.replace("\\", "/")] = "missing"
    return fp


def diff_between(before: dict[str, str], after: dict[str, str]) -> list[str]:
    keys = set(before) | set(after)
    return sorted(k for k in keys if before.get(k, "missing") != after.get(k, "missing"))


def snapshot_text(ws: Path, max_chars: int) -> str:
    """Markdown block describing the current code state for a handoff."""
    if not is_git(ws):
        return "_Workspace is not a git repository; no diff available. See relevant files below._\n"
    parts = []
    _, head = _git(ws, "log", "-1", "--format=%h %s")
    parts.append(f"HEAD: `{head.strip() or '(no commits)'}`\n")
    _, status = _git(ws, "status", "--short", "-uall")
    status = "\n".join(l for l in status.splitlines() if ".relay/" not in l)
    parts.append("git status --short:\n```\n" + (status or "(clean)") + "\n```\n")
    _, diff = _git(ws, "diff", "HEAD", "--", ".", ":(exclude).relay")
    if not diff.strip():
        _, diff = _git(ws, "diff", "--", ".", ":(exclude).relay")
    if len(diff) > max_chars:
        diff = diff[:max_chars] + f"\n... [diff truncated at {max_chars} chars]\n"
    parts.append("git diff (uncommitted work, relative to HEAD):\n```diff\n" + (diff or "(none)") + "\n```\n")
    return "\n".join(parts)
