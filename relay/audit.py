"""Configuration and context audit (read-only, no model calls).

    python -m relay.audit [workspace]        or the MCP tool orchestrator_audit

Looks at what Codex puts in front of the model on every turn and reports, without changing anything:

- speed tier: configured value and what recent threads actually ran with;
- instruction files (global and project AGENTS.md / AGENTS.override.md): size, estimated tokens,
  and whether they exceed Codex's project-doc size limit;
- what a recent thread in this workspace was actually given (from its session log);
- duplicated lines across instruction files and skill descriptions;
- possible conflicts (two rules on the same topic, one negated) - flagged for a human, not decided;
- stale references (paths that no longer exist, tool names this plugin no longer has);
- skills: how many descriptions are always listed and how large they are (bodies load on demand);
- Codex's own memory files: their size and how much of them recent threads read;
- this plugin's own instructions and tool definitions: size and whether they changed since the last
  audit (a change re-sends that prefix uncached once; within a version it never changes).

Validity rule: the result carries `inputs_hash` over every file it read; it is stale as soon as
any of those files changes. Nothing is cached between calls except the plugin's own hash.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tomllib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, observe
from .config import codex_home

EST = 4
PROJECT_DOC_MAX_BYTES_DEFAULT = 32 * 1024  # Codex default for project_doc_max_bytes (configurable)
DOC_NAMES = ("AGENTS.override.md", "AGENTS.md")
NEG = re.compile(r"\b(not|never|don't|dont|do not|avoid|no longer|without)\b|不要|不得|不能|别|禁止|勿|无需|不用|取消", re.I)
RULEISH = re.compile(r"^\s*([-*]|\d+\.)\s+|必须|不要|不得|always|never|must|should|don't|do not|只|始终|默认", re.I)
OLD_TOOLS = re.compile(r"\brelay_(start|record|escalate|handback|status|finish)\b")
PATHREF = re.compile(r"`([^`\s]*[\\/][^`\s]*)`|(?<![\w`])([A-Za-z]:\\[^\s`'\"，。)）]+)")


def _toml(path: Path) -> dict:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _git_root(ws: Path) -> Path:
    for p in [ws, *ws.parents]:
        if (p / ".git").exists():
            return p
    return ws


def instruction_files(ws: Path, home: Path) -> list[dict]:
    cfg = _toml(home / "config.toml")
    names = list(DOC_NAMES) + list(cfg.get("project_doc_fallback_filenames") or [])
    out = []
    for n in ("AGENTS.override.md", "AGENTS.md"):
        f = home / n
        if f.is_file():
            out.append({"path": f, "scope": "global"})
            break  # Codex uses the override instead of AGENTS.md when both exist
    root = _git_root(ws)
    # Codex reads one instruction file per directory from the project root down to the working dir.
    dirs = [root] + ([root / p for p in _prefixes(ws.relative_to(root))] if ws != root else [])
    for d in dirs:
        for n in names:
            f = d / n
            if f.is_file():
                out.append({"path": f, "scope": "project"})
                break
    limit = int(cfg.get("project_doc_max_bytes") or PROJECT_DOC_MAX_BYTES_DEFAULT)
    for item in out:
        b = item["path"].stat().st_size
        item.update({"bytes": b, "est_tokens": b // EST,
                     "over_limit": item["scope"] == "project" and b > limit})
    return out


def _prefixes(rel: Path) -> list[Path]:
    parts = rel.parts
    return [Path(*parts[: i + 1]) for i in range(len(parts))]


def _skill_desc(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return ""
    d = re.search(r"^description:\s*(.*?)(?=^\w[\w-]*:|\Z)", m.group(1), re.S | re.M)
    return re.sub(r"\s+", " ", d.group(1)).strip().strip("'\"") if d else ""


def skills(home: Path, shown_paths: list[str] | None) -> dict:
    if shown_paths:
        paths = [Path(p) for p in shown_paths]
        source = "skills Codex listed in this workspace's latest thread (session log)"
    else:
        paths = []
        for root in (home / "skills", Path.home() / ".agents" / "skills"):
            paths += sorted(root.glob("*/SKILL.md"))
        source = "skill folders on disk (no session log to tell which are listed)"
    items = []
    for p in paths:
        d = _skill_desc(p)
        items.append({"skill": p.parent.name, "path": str(p), "description_bytes": len(d.encode("utf-8")),
                      "description": d})
    total = sum(i["description_bytes"] for i in items)
    return {"source": source, "count": len(items), "description_bytes_total": total,
            "est_tokens": total // EST,
            "largest": [{k: i[k] for k in ("skill", "description_bytes")}
                        for i in sorted(items, key=lambda i: -i["description_bytes"])[:5]],
            "_items": items}


def _latest_world_state(ws: Path, home: Path, days: int = 14) -> dict | None:
    """The most recent full world_state Codex logged for a thread whose cwd is this workspace."""
    root = home / "sessions"
    if not root.is_dir():
        return None
    files = sorted(root.glob("*/*/*/rollout-*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:200]
    target = str(ws).lower().rstrip("\\/")
    for f in files:
        state, cwd = None, None
        for e in observe._events(f):
            p = e.get("payload") or {}
            if e.get("type") == "session_meta":
                cwd = str(p.get("cwd") or "").lower().rstrip("\\/")
                if cwd != target:
                    break
            elif e.get("type") == "world_state" and p.get("full"):
                state = p.get("state") or {}
            elif p.get("type") == "thread_settings_applied" and state is not None:
                state.setdefault("_service_tier", (p.get("thread_settings") or {}).get("service_tier"))
        if cwd == target and state is not None:
            return {"file": f.name, "state": state}
    return None


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _norm(s: str) -> str:
    s = re.sub(r"^\s*([-*>#]+|\d+\.)\s*", "", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _tokens(s: str) -> set[str]:
    words = set(re.findall(r"[a-z0-9_]{3,}", s.lower()))
    cjk = re.findall(r"[一-鿿]", s)
    return words | {a + b for a, b in zip(cjk, cjk[1:])}


def duplicates(sources: dict[str, list[str]]) -> list[dict]:
    seen = defaultdict(list)
    for name, lines in sources.items():
        for i, l in enumerate(lines, 1):
            n = _norm(l)
            if len(n) >= 24:
                seen[n].append(f"{name}:{i}")
    return [{"text": k[:100], "locations": v} for k, v in seen.items() if len(v) > 1][:50]


def conflicts(sources: dict[str, list[str]]) -> list[dict]:
    rules = []
    for name, lines in sources.items():
        for i, l in enumerate(lines, 1):
            if 8 <= len(l.strip()) <= 300 and RULEISH.search(l):
                rules.append((f"{name}:{i}", l.strip(), _tokens(l), bool(NEG.search(l))))
    out = []
    for a in range(len(rules)):
        for b in range(a + 1, len(rules)):
            ra, rb = rules[a], rules[b]
            if ra[3] == rb[3] or not ra[2] or not rb[2]:
                continue
            j = len(ra[2] & rb[2]) / len(ra[2] | rb[2])
            if j >= 0.5:
                out.append({"a": f"{ra[0]}: {ra[1][:120]}", "b": f"{rb[0]}: {rb[1][:120]}",
                            "similarity": round(j, 2),
                            "why": "same topic, one says not to: check by hand"})
    return out[:30]


def stale_refs(files: list[dict], ws: Path) -> list[dict]:
    from .tools import TOOLS  # current tool names
    out = []
    for item in files:
        f = item["path"]
        for i, l in enumerate(_lines(f), 1):
            for m in OLD_TOOLS.finditer(l):
                out.append({"where": f"{f}:{i}", "ref": m.group(0), "why": "tool renamed (now orchestrator_*)"})
            for m in re.finditer(r"\borchestrator_[a-z]+\b", l):
                if m.group(0) not in TOOLS and m.group(0) not in ("orchestrator_expert", "orchestrator_run",
                                                                  "orchestrator_mcp", "orchestrator_panel"):
                    out.append({"where": f"{f}:{i}", "ref": m.group(0), "why": "no such orchestrator tool"})
            for m in PATHREF.finditer(l):
                ref = (m.group(1) or m.group(2) or "").rstrip(".,;:")
                if not ref or any(c in ref for c in "*<>{}$%") or "://" in ref or ref.startswith(("-", "/")):
                    continue
                cand = [Path(ref).expanduser(), f.parent / ref, ws / ref]
                if not any(c.exists() for c in cand):
                    out.append({"where": f"{f}:{i}", "ref": ref, "why": "path not found"})
    return out[:50]


MEMORY_HINT = re.compile(r"[\\/]\.codex[\\/]memories[\\/]", re.I)


def codex_memories(home: Path, recent: int = 30) -> dict:
    """Codex's own memory files (a Codex feature, not this plugin): their size, and how much of them
    recent threads actually read through shell commands. Reported only; never changed."""
    cfg = _toml(home / "config.toml")
    mdir = home / "memories"
    files = {}
    for name in ("MEMORY.md", "memory_summary.md", "raw_memories.md"):
        f = mdir / name
        if f.is_file():
            files[name] = f.stat().st_size
    summaries = list((mdir / "rollout_summaries").glob("*")) if (mdir / "rollout_summaries").is_dir() else []
    threads = reading = 0
    read_bytes = []
    root = home / "sessions"
    if root.is_dir():
        for f in sorted(root.glob("*/*/*/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:recent]:
            threads += 1
            b = 0
            for e in observe._events(f):
                it = (e.get("payload") or {}).get("item") or {}
                if it.get("type") == "CommandExecution" and MEMORY_HINT.search(" ".join(it.get("command") or [])):
                    b += observe._size(it.get("aggregated_output"))
            if b:
                reading += 1
                read_bytes.append(b)
    avg = int(sum(read_bytes) / len(read_bytes)) if read_bytes else 0
    return {
        "enabled": {"features.memories": (cfg.get("features") or {}).get("memories"),
                    "memories.use_memories": (cfg.get("memories") or {}).get("use_memories"),
                    "memories.generate_memories": (cfg.get("memories") or {}).get("generate_memories")},
        "files_bytes": files,
        "rollout_summaries": {"count": len(summaries), "bytes": sum(p.stat().st_size for p in summaries if p.is_file())},
        "recent_threads": threads, "threads_reading_memories": reading,
        "avg_bytes_read_per_reading_thread": avg, "avg_est_tokens": avg // EST,
        "note": "Codex feature, outside this plugin; reads counted from shell commands touching .codex/memories",
    }


def own_injection(home: Path) -> dict:
    from .mcp_server import INSTRUCTIONS, tool_list
    tools = json.dumps(tool_list(), ensure_ascii=False, sort_keys=True)
    h = hashlib.sha1((INSTRUCTIONS + tools).encode("utf-8")).hexdigest()[:12]
    state_file = home / "orchestrator" / "audit-state.json"
    try:
        prev = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        prev = {}
    changed = prev.get("injection_hash") not in (None, h)
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({"injection_hash": h, "version": __version__}), encoding="utf-8")
    except OSError:
        pass
    b = len(INSTRUCTIONS.encode("utf-8")) + len(tools.encode("utf-8"))
    return {"version": __version__, "bytes": b, "est_tokens": b // EST, "hash": h,
            "changed_since_last_audit": changed if prev else "first audit",
            "previous_version": prev.get("version"),
            "note": "fixed text per version (no per-call content), so it stays in the prompt cache; a version "
                    "change re-sends it uncached once"}


def audit(ws: Path, home: Path | None = None) -> dict:
    home = home or codex_home()
    cfg = _toml(home / "config.toml")
    files = instruction_files(ws, home)
    ws_state = _latest_world_state(ws, home)
    shown = None
    measured = None
    if ws_state:
        st = ws_state["state"]
        hs = (st.get("host_skills") or {}).get("entries") or {}
        shown = []
        for k, v in hs.items():
            try:
                path = json.loads(k)[-1]
            except (json.JSONDecodeError, IndexError, TypeError):
                continue
            if (v or {}).get("shown"):
                shown.append(path)
        am = (st.get("agents_md") or {}).get("text") or ""
        measured = {"from": ws_state["file"], "agents_md_bytes": len(am.encode("utf-8")),
                    "agents_md_est_tokens": len(am.encode("utf-8")) // EST, "skills_listed": len(shown),
                    "cloud_skills_tokens": ((st.get("cloud_skills") or {}).get("usage") or {}).get("tokens")}
    sk = skills(home, shown)
    sources = {str(f["path"]): _lines(f["path"]) for f in files}
    sources.update({f"skill:{i['skill']}": [i["description"]] for i in sk.pop("_items")})
    recent = Counter()
    root = home / "sessions"
    if root.is_dir():
        for f in sorted(root.glob("*/*/*/rollout-*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:30]:
            for s in observe.summarise_rollout(f)["settings_seen"]:
                if s.get("service_tier"):
                    recent[s["service_tier"]] += 1
                    break
    inputs = hashlib.sha1()
    for f in files:
        inputs.update(f["path"].read_bytes())
    inputs.update(json.dumps(sk["largest"]).encode())
    suggestions = []
    for f in files:
        if f["over_limit"]:
            suggestions.append(f"{f['path']} is {f['bytes']} bytes, over the project doc limit: Codex cuts it off. "
                               "Move detail into skills or docs that load on demand.")
        elif f["est_tokens"] > 1500:
            suggestions.append(f"{f['path']} is ~{f['est_tokens']} tokens and is sent on every turn; move long "
                               "reference sections into a skill or a doc the thread reads when needed.")
    dup = duplicates(sources)
    con = conflicts(sources)
    stale = stale_refs(files, ws)
    if dup:
        suggestions.append(f"{len(dup)} duplicated line(s) across instructions/skills: keep one copy.")
    if con:
        suggestions.append(f"{len(con)} possible conflict(s): read both lines and keep the one you mean.")
    if stale:
        suggestions.append(f"{len(stale)} stale reference(s): update or remove them.")
    mem = codex_memories(home)
    if mem["threads_reading_memories"] and mem["avg_bytes_read_per_reading_thread"] > 8000:
        suggestions.append(f"{mem['threads_reading_memories']} of the last {mem['recent_threads']} threads read Codex's "
                           f"memory files, ~{mem['avg_bytes_read_per_reading_thread']} bytes each (MEMORY.md is "
                           f"{mem['files_bytes'].get('MEMORY.md', 0)} bytes). If much of it is stale, prune it in "
                           "Codex's memory settings; this plugin does not touch it.")
    tier = cfg.get("service_tier")
    if any(t not in ("default", None) for t in recent):
        suggestions.append("Some recent threads ran on a faster speed tier; check how your plan charges it.")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "workspace": str(ws),
        "inputs_hash": inputs.hexdigest()[:12],
        "valid_until": "any audited file changes (compare inputs_hash) - rerun then",
        "speed_tier": {"configured": tier or "not set (Codex default)", "recent_threads": dict(recent),
                       "note": "reported only; this plugin never changes it"},
        "model_defaults": {"model": cfg.get("model"), "reasoning_effort": cfg.get("model_reasoning_effort"),
                           "note": "the Desktop picker decides per thread; reported only"},
        "instructions": [{**{k: v for k, v in f.items() if k != "path"}, "path": str(f["path"])} for f in files],
        "measured_injection": measured or "unknown (no local session log for this workspace)",
        "skills": sk,
        "duplicates": dup,
        "possible_conflicts": con,
        "stale_references": stale,
        "codex_memories": mem,
        "own_injection": own_injection(home),
        "suggestions": suggestions,
    }


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ws = Path(argv[0] if argv else ".").resolve()
    print(json.dumps(audit(ws), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
