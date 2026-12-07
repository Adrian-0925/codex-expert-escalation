"""Relay on/off switch and default models, used by the control panel (relay_panel.pyw).

Codex's own config file is never edited as text here: every change to it goes through the
documented `codex app-server` requests `config/batchWrite` and `skills/config/write`, the same
writer Codex Desktop uses. Only Relay's own files (config/relay.toml and the optional
relay_expert agent) are edited directly.

What the switch does:
  on  -> mcp_servers.<name>.enabled = true, relay skill enabled
  off -> mcp_servers.<name>.enabled = false, relay skill disabled (hidden from `$` completion)
Optionally it also moves Codex's default model to the executor role while Relay is on and
puts the previous default back when it is switched off.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tomllib
from pathlib import Path

from . import codex_cli
from .config import REPO_ROOT, load

EFFORTS = ["low", "medium", "high", "xhigh", "max", "ultra"]
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,80}$")

RELAY_TOML = REPO_ROOT / "config" / "relay.toml"
EXAMPLE_TOML = REPO_ROOT / "config" / "relay.example.toml"
PANEL_STATE = REPO_ROOT / "config" / "panel-state.json"


def codex_home() -> Path:
    env = os.environ.get("CODEX_HOME")
    return Path(env) if env else Path.home() / ".codex"


def skill_path(home: Path | None = None) -> Path:
    return (home or codex_home()) / "skills" / "relay" / "SKILL.md"


def _server_name() -> str:
    return load(None).expert.get("mcp_server_name", "relay")


def _read_codex_config(home: Path) -> dict:
    p = home / "config.toml"
    if not p.is_file():
        return {}
    with p.open("rb") as fh:
        return tomllib.load(fh)


def _skill_enabled(cfg: dict, skill: Path) -> bool:
    want = os.path.normcase(os.path.abspath(skill))
    for entry in (cfg.get("skills") or {}).get("config") or []:
        path = entry.get("path")
        if path and os.path.normcase(os.path.abspath(path)) == want:
            return entry.get("enabled", True) is not False
    return True


def _read_state() -> dict:
    try:
        return json.loads(PANEL_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(state: dict) -> None:
    PANEL_STATE.parent.mkdir(parents=True, exist_ok=True)
    PANEL_STATE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def status() -> dict:
    """Current switch position, Codex default model and Relay roles. Reads files only."""
    home = codex_home()
    cfg = _read_codex_config(home)
    name = _server_name()
    server = (cfg.get("mcp_servers") or {}).get(name)
    skill = skill_path(home)
    installed = server is not None and skill.is_file()
    server_on = server is not None and server.get("enabled", True) is not False
    skill_on = skill.is_file() and _skill_enabled(cfg, skill)
    state = _read_state()
    return {
        "installed": installed,
        "enabled": installed and server_on and skill_on,
        "server_enabled": server_on,
        "skill_enabled": skill_on,
        "codex_default": {"model": cfg.get("model"), "effort": cfg.get("model_reasoning_effort")},
        "roles": dict(load(None).roles),
        "follow_default": bool(state.get("follow_default", False)),
        "saved_default": state.get("saved_default"),
        "workspace_note": "A project's .relay/relay.toml, if present, overrides these roles in that project.",
    }


def list_models(cmd: list[str] | None = None, timeout: float = 20) -> list[dict]:
    """Models this account can use, from Codex's own catalog (`model/list`; no model call)."""
    cmd = cmd or codex_cli.resolve_command(load(None).expert.get("codex_command", "auto"))
    out, cursor = [], None
    with codex_cli.AppServer(cmd, timeout) as srv:
        for _ in range(10):
            res = srv.request("model/list", {"cursor": cursor} if cursor else {})
            for m in res.get("data") or []:
                if m.get("hidden"):
                    continue
                efforts = [e.get("reasoningEffort") for e in m.get("supportedReasoningEfforts") or []]
                out.append({
                    "id": m.get("model") or m.get("id"),
                    "name": m.get("displayName") or m.get("model"),
                    "efforts": [e for e in efforts if e] or list(EFFORTS),
                    "default_effort": m.get("defaultReasoningEffort"),
                    "is_default": bool(m.get("isDefault")),
                })
            cursor = res.get("nextCursor")
            if not cursor:
                break
    return out


def _check(model: str, effort: str) -> None:
    if not _ID.match(model or ""):
        raise ValueError(f"invalid model id: {model!r}")
    if effort not in EFFORTS:
        raise ValueError(f"invalid reasoning effort: {effort!r}")


def _codex_edits(cmd: list[str] | None, edits: list[dict], skill_on: bool | None) -> None:
    cmd = cmd or codex_cli.resolve_command(load(None).expert.get("codex_command", "auto"))
    with codex_cli.AppServer(cmd) as srv:
        if skill_on is not None:
            srv.request("skills/config/write", {"path": str(skill_path()), "enabled": skill_on})
        if edits:
            srv.request("config/batchWrite", {"edits": edits, "reloadUserConfig": True})


def _default_edits(model: str | None, effort: str | None) -> list[dict]:
    edits = []
    if model:
        edits.append({"keyPath": "model", "mergeStrategy": "replace", "value": model})
    if effort:
        edits.append({"keyPath": "model_reasoning_effort", "mergeStrategy": "replace", "value": effort})
    return edits


def set_enabled(on: bool, follow_default: bool = False, cmd: list[str] | None = None) -> dict:
    """Switch Relay on or off for new Codex threads.

    With follow_default, switching on saves Codex's current default model and sets the default to
    the executor role; switching off (or turning follow_default off) restores the saved default.
    """
    st = status()
    if not st["installed"]:
        raise RuntimeError("Relay is not installed; run scripts\\install.ps1 first")
    state = _read_state()
    edits = [{"keyPath": f"mcp_servers.{_server_name()}.enabled", "mergeStrategy": "upsert", "value": on}]
    if on and follow_default:
        roles = st["roles"]
        _check(roles["executor_model"], roles["executor_reasoning_effort"])
        if "saved_default" not in state:
            state["saved_default"] = st["codex_default"]
        edits += _default_edits(roles["executor_model"], roles["executor_reasoning_effort"])
    elif state.get("saved_default") is not None:  # switched off, or no longer following
        saved = state.pop("saved_default")
        if saved.get("model"):
            edits += _default_edits(saved.get("model"), saved.get("effort"))
    state["follow_default"] = follow_default
    _codex_edits(cmd, edits, skill_on=on)
    _write_state(state)
    return status()


# --- Relay's own files ------------------------------------------------------------------

def _set_toml_keys(path: Path, section: str, values: dict) -> None:
    """Set `key = "value"` lines inside [section], keeping comments and every other line."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    header = re.compile(r"^\s*\[\s*([^\]]+?)\s*\]\s*(#.*)?$")
    start = end = None
    for i, line in enumerate(lines):
        m = header.match(line)
        if m and start is None and m.group(1) == section:
            start = i
        elif m and start is not None and end is None:
            end = i
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        start, end = len(lines) - 1, len(lines)
    end = len(lines) if end is None else end
    pending = dict(values)
    for i in range(start + 1, end):
        m = re.match(r"^(\s*)([A-Za-z0-9_]+)(\s*=\s*)([^#]*?)(\s*#.*)?$", lines[i])
        if m and m.group(2) in pending:
            lines[i] = f"{m.group(1)}{m.group(2)}{m.group(3)}{json.dumps(pending.pop(m.group(2)))}{m.group(5) or ''}"
    insert_at = end
    while insert_at > start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    for k, v in pending.items():
        lines.insert(insert_at, f"{k} = {json.dumps(v)}")
        insert_at += 1
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with path.open("rb") as fh:
        tomllib.load(fh)  # refuse to leave a broken file behind (raises on error)


def set_roles(executor_model: str, executor_effort: str, expert_model: str, expert_effort: str,
              cmd: list[str] | None = None) -> dict:
    """Change the default executor/expert models in config/relay.toml.

    Also updates the optional native `relay_expert` agent, and — when Relay is on and the panel
    is set to follow — Codex's default model.
    """
    _check(executor_model, executor_effort)
    _check(expert_model, expert_effort)
    if not RELAY_TOML.is_file():
        shutil.copyfile(EXAMPLE_TOML, RELAY_TOML)
    backup = RELAY_TOML.read_bytes()
    try:
        _set_toml_keys(RELAY_TOML, "roles", {
            "executor_model": executor_model, "executor_reasoning_effort": executor_effort,
            "expert_model": expert_model, "expert_reasoning_effort": expert_effort,
        })
    except Exception:
        RELAY_TOML.write_bytes(backup)
        raise
    agent = codex_home() / "agents" / "relay_expert.toml"
    if agent.is_file():
        _set_toml_keys_top(agent, {"model": expert_model, "model_reasoning_effort": expert_effort})
    st = status()
    if st["enabled"] and st["follow_default"]:
        _codex_edits(cmd, _default_edits(executor_model, executor_effort), skill_on=None)
        st = status()
    return st


def _set_toml_keys_top(path: Path, values: dict) -> None:
    """Like _set_toml_keys, for keys before the first [section] header."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    first = next((i for i, ln in enumerate(lines) if re.match(r"^\s*\[", ln)), len(lines))
    pending = dict(values)
    for i in range(first):
        m = re.match(r"^(\s*)([A-Za-z0-9_]+)(\s*=\s*)([^#]*?)(\s*#.*)?$", lines[i])
        if m and m.group(2) in pending:
            lines[i] = f"{m.group(1)}{m.group(2)}{m.group(3)}{json.dumps(pending.pop(m.group(2)))}{m.group(5) or ''}"
    for k, v in pending.items():
        lines.insert(first, f"{k} = {json.dumps(v)}")
    new = "\n".join(lines) + "\n"
    tomllib.loads(new)
    path.write_text(new, encoding="utf-8")
