"""Persistent task state under <workspace>/.relay/. Every change is written atomically."""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def workspace_lock(workspace: str) -> threading.RLock:
    key = os.path.normcase(os.path.abspath(workspace))
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Store:
    def __init__(self, workspace: str):
        ws = Path(workspace)
        if not ws.is_absolute():
            raise ValueError("workspace must be an absolute path")
        if not ws.is_dir():
            raise ValueError(f"workspace does not exist: {workspace}")
        self.workspace = ws
        self.root = ws / ".relay"

    # ---- paths -------------------------------------------------------------
    def task_dir(self, task_id: str) -> Path:
        return self.root / "tasks" / task_id

    def state_path(self, task_id: str) -> Path:
        return self.task_dir(task_id) / "state.json"

    @property
    def active_path(self) -> Path:
        return self.root / "active"

    # ---- active task ---------------------------------------------------------
    def active_task_id(self) -> str | None:
        try:
            tid = self.active_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None
        return tid if tid and self.state_path(tid).is_file() else None

    def set_active(self, task_id: str | None) -> None:
        if task_id is None:
            try:
                self.active_path.unlink()
            except FileNotFoundError:
                pass
        else:
            atomic_write(self.active_path, task_id + "\n")

    # ---- load / save ---------------------------------------------------------
    def new_task_id(self) -> str:
        return time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)

    def load(self, task_id: str) -> dict:
        return json.loads(self.state_path(task_id).read_text(encoding="utf-8"))

    def save(self, state: dict) -> None:
        state["updated_at"] = now()
        atomic_write(self.state_path(state["task_id"]),
                     json.dumps(state, ensure_ascii=False, indent=2))

    def ledger(self, event: dict) -> None:
        """Append-only audit log for the workspace (one JSON object per line)."""
        self.root.mkdir(parents=True, exist_ok=True)
        event = {"ts": now(), **event}
        with (self.root / "ledger.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def ensure_gitignore(self) -> None:
        gi = self.root / ".gitignore"
        if not gi.exists():
            atomic_write(gi, "# Codex Expert Escalation (orchestrator plugin) working state; not part of the project.\n*\n")
