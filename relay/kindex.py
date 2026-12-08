"""Lightweight index of a project's own documentation, for reading sections on demand.

The index (.relay/index.json) holds only a map: for each Markdown file in the project (README,
AGENTS.md, HANDOFF.md, docs/**), its headings with line ranges and a content hash. The thread
looks a topic up, then reads just those lines instead of whole files.

Update and invalidation rules (checked on every lookup, so a stale entry is never returned):
- an entry is valid only while its file's SHA-1 is unchanged; a changed file is re-indexed;
- a file that disappeared is dropped; a new Markdown file is added;
- the index records when and from which files it was built.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .state import atomic_write, now

GLOBS = ("*.md", "docs/**/*.md", ".codex/**/*.md")
SKIP = (".relay", ".git", "node_modules", ".venv", "venv")
MAX_FILES = 300


def _path(ws: Path) -> Path:
    return ws / ".relay" / "index.json"


def _files(ws: Path) -> list[Path]:
    out = set()
    for g in GLOBS:
        for f in ws.glob(g):
            if f.is_file() and not any(part in SKIP for part in f.relative_to(ws).parts):
                out.add(f)
    return sorted(out)[:MAX_FILES]


def _sha(f: Path) -> str:
    return hashlib.sha1(f.read_bytes()).hexdigest()


def _sections(f: Path) -> list[dict]:
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    heads, fence = [], False
    for i, l in enumerate(lines, 1):
        if l.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"^(#{1,4})\s+(.*\S)", l)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    out, trail = [], []
    for k, (line, level, title) in enumerate(heads):
        end = len(lines)
        for line2, level2, _ in heads[k + 1:]:
            if level2 <= level:
                end = line2 - 1
                break
        trail = [t for t in trail if t[0] < level] + [(level, title)]
        out.append({"title": title, "path": " > ".join(t for _, t in trail), "start": line, "end": end,
                    "lines": end - line + 1})
    if not heads:
        out.append({"title": f.name, "path": f.name, "start": 1, "end": len(lines), "lines": len(lines)})
    return out


def refresh(ws: Path) -> dict:
    """Bring the index up to date; returns what changed."""
    p = _path(ws)
    try:
        idx = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        idx = {"files": {}}
    changes = {"added": [], "updated": [], "removed": []}
    current = {str(f.relative_to(ws)).replace("\\", "/"): f for f in _files(ws)}
    for rel in list(idx["files"]):
        if rel not in current:
            del idx["files"][rel]
            changes["removed"].append(rel)
    for rel, f in current.items():
        sha = _sha(f)
        old = idx["files"].get(rel)
        if old and old["sha1"] == sha:
            continue
        idx["files"][rel] = {"sha1": sha, "indexed_at": now(), "sections": _sections(f)}
        changes["updated" if old else "added"].append(rel)
    if any(changes.values()) or not p.exists():
        idx["built_at"] = now()
        idx["rule"] = "entries are valid only while the file's sha1 matches; checked on every lookup"
        atomic_write(p, json.dumps(idx, ensure_ascii=False, indent=1))
    return {"index": idx, "changes": changes}


def lookup(ws: Path, query: str, limit: int = 10) -> dict:
    r = refresh(ws)
    words = [w for w in re.split(r"\s+", query.lower().strip()) if w]
    hits = []
    for rel, entry in r["index"]["files"].items():
        for s in entry["sections"]:
            hay = (rel + " " + s["path"]).lower()
            score = sum(1 for w in words if w in hay)
            if score:
                hits.append((score, -s["lines"], rel, s))
    hits.sort(key=lambda h: (-h[0], h[1]))
    return {"query": query, "refreshed": {k: v for k, v in r["changes"].items() if v},
            "hits": [{"file": rel, "section": s["path"], "lines": f"{s['start']}-{s['end']}",
                      "read_with": f"lines {s['start']}-{s['end']} of {rel}"} for _, _, rel, s in hits[:limit]]}


def outline(ws: Path, max_depth: int = 2) -> dict:
    r = refresh(ws)
    files = {}
    for rel, entry in r["index"]["files"].items():
        files[rel] = [f"{s['start']}-{s['end']} {s['path']}" for s in entry["sections"]
                      if s["path"].count(" > ") < max_depth]
    return {"built_at": r["index"].get("built_at"), "refreshed": {k: v for k, v in r["changes"].items() if v},
            "files": files}
