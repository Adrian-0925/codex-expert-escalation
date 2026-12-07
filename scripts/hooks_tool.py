"""Add or remove the optional orchestrator usage hook in $CODEX_HOME/hooks.json (backup first).

    python scripts/hooks_tool.py add      # then approve/trust the new hook in Codex Desktop
    python scripts/hooks_tool.py remove
    python scripts/hooks_tool.py show

Only the orchestrator entry under "PostModelRequest" is touched; every other hook is left as it is.
Codex requires non-managed hooks to be reviewed and trusted before they run, so after `add`
the hook stays inactive until you trust it in Codex.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ENTRY = REPO / "orchestrator_usage_hook.py"
EVENT = "PostModelRequest"
MARK = "orchestrator_usage_hook.py"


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


def is_ours(group: dict) -> bool:
    return any(MARK in (h.get("command", "") + h.get("commandWindows", "")) for h in group.get("hooks", []))


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else "show"
    path = codex_home() / "hooks.json"
    data = load(path)
    groups = data.setdefault("hooks", {}).setdefault(EVENT, [])
    ours = [g for g in groups if is_ours(g)]
    if action == "show":
        print(json.dumps(ours, indent=2) if ours else "orchestrator usage hook not installed")
        return 0
    if action == "add":
        if ours:
            print("already installed")
            return 0
        py = sys.executable
        groups.append({"hooks": [{
            "type": "command",
            "command": f'"{py}" "{ENTRY}"',
            "commandWindows": f'& "{py}" "{ENTRY}"',
            "timeout": 10,
        }]})
        save(path, data)
        print(f"added {EVENT} hook -> {ENTRY}; trust it in Codex before it runs")
        return 0
    if action == "remove":
        if not ours:
            print("not installed")
            return 0
        data["hooks"][EVENT] = [g for g in groups if not is_ours(g)]
        if not data["hooks"][EVENT]:
            del data["hooks"][EVENT]
        save(path, data)
        print("removed")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
