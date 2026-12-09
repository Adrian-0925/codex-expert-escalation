"""Add or remove the optional orchestrator hooks in $CODEX_HOME/hooks.json (backup first).

    python scripts/hooks_tool.py add [usage|rewrite|all]      # default: usage
    python scripts/hooks_tool.py remove [usage|rewrite|all]   # default: usage
    python scripts/hooks_tool.py show

usage    PostModelRequest: logs per-request token usage while an orchestrator task is active.
rewrite  PreToolUse (Bash): runs a plain test command the thread typed itself through the run
         wrapper. To rewrite a command Codex requires permissionDecision "allow", so a rewritten
         test command may skip an approval prompt it would otherwise get (the sandbox still applies).

Only this tool's own entries are touched; every other hook is left as it is. Codex requires
non-managed hooks to be reviewed and trusted before they run, so after `add` a hook stays
inactive until you trust it in Codex.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOKS = {
    "usage": {"event": "PostModelRequest", "entry": REPO / "orchestrator_usage_hook.py", "matcher": None},
    "rewrite": {"event": "PreToolUse", "entry": REPO / "orchestrator_rewrite_hook.py", "matcher": "Bash"},
}


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def load(path: Path) -> dict:
    if not path.exists():
        return {"hooks": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, data: dict) -> None:
    if path.exists():
        backup = path.with_name(f"{path.name}.relay-backup-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
        print(f"backup: {backup}")
    tmp = path.with_name(path.name + ".relay.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def is_ours(group: dict, name: str) -> bool:
    mark = HOOKS[name]["entry"].name
    return any(mark in (h.get("command", "") + h.get("commandWindows", "")) for h in group.get("hooks", []))


def _names(arg: str | None) -> list[str] | None:
    if arg in (None, "usage"):
        return ["usage"]
    if arg == "rewrite":
        return ["rewrite"]
    if arg == "all":
        return list(HOOKS)
    return None


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else "show"
    path = codex_home() / "hooks.json"
    data = load(path)
    hooks = data.setdefault("hooks", {})
    if action == "show":
        found = {n: [g for g in hooks.get(h["event"], []) if is_ours(g, n)] for n, h in HOOKS.items()}
        for n, groups in found.items():
            print(f"{n}: " + (json.dumps(groups, indent=2) if groups else "not installed"))
        return 0
    names = _names(argv[2] if len(argv) > 2 else None)
    if action not in ("add", "remove") or names is None:
        print(__doc__)
        return 2
    changed = False
    for n in names:
        h = HOOKS[n]
        groups = hooks.setdefault(h["event"], [])
        ours = [g for g in groups if is_ours(g, n)]
        if action == "add":
            if ours:
                print(f"{n}: already installed")
                continue
            py = sys.executable
            group = {"hooks": [{
                "type": "command",
                "command": f'"{py}" "{h["entry"]}"',
                "commandWindows": f'& "{py}" "{h["entry"]}"',
                "timeout": 10,
            }]}
            if h["matcher"]:
                group = {"matcher": h["matcher"], **group}
            groups.append(group)
            changed = True
            print(f"{n}: added {h['event']} hook -> {h['entry']}; trust it in Codex before it runs")
        else:
            if not ours:
                print(f"{n}: not installed")
            else:
                hooks[h["event"]] = [g for g in groups if not is_ours(g, n)]
                changed = True
                print(f"{n}: removed")
        if not hooks.get(h["event"]):
            hooks.pop(h["event"], None)
    if changed:
        save(path, data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
