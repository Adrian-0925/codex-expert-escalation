"""Orchestrator on/off switch, plugin install and the expert model, used by the
control panel (orchestrator_panel.pyw) and the install scripts.

Codex's own config file is never edited as text here: every change to it goes through the
documented `codex app-server` requests (`config/batchWrite`, `skills/config/write`,
`marketplace/add`, `plugin/install`, `plugin/uninstall`, `marketplace/remove`), the same
writer Codex Desktop uses. Only Orchestrator's own files (its orchestrator.toml and the optional
orchestrator_expert agent) are edited directly.

Orchestrator is registered in one of two ways:
  plugin (default) -> [plugins."orchestrator@codex-orchestrator"]; the plugin brings the MCP server
                      and skill. Its switch is also in Codex Settings > Plugins.
  direct (older)   -> [mcp_servers.orchestrator] plus a copy of the skill in ~/.codex/skills/orchestrator.
What the switch here does:
  plugin -> plugins."orchestrator@codex-orchestrator".enabled = on
  direct -> mcp_servers.<name>.enabled = on, orchestrator skill enabled/disabled
Versions up to 0.2.0 were called "relay" (plugin relay@codex-relay, [mcp_servers.relay],
~/.codex/skills/relay); status() reports those as `legacy` and install.ps1 removes them.
A running Codex Desktop does not see changes written by another process; they take effect
after Desktop is restarted (verified on Desktop 26.1201.5006.0).

The executor model is not set here: it is whatever model the Codex thread runs, chosen in
Desktop's own model picker (Desktop remembers that choice itself; config.toml's `model` did not
decide it in testing).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tomllib
from pathlib import Path

from . import codex_cli
from .config import (LEGACY_MARKETPLACES, LEGACY_PLUGIN_IDS, LEGACY_SERVER_NAME, MARKETPLACE_NAME,
                     PLUGIN_ID, PLUGIN_NAME, REPO_ROOT, codex_home, legacy_config_paths, load,
                     user_config_path)

EFFORTS = ["low", "medium", "high", "xhigh", "max", "ultra"]
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,80}$")
INSTALL_SCRIPT = "scripts\\install.ps1" if sys.platform == "win32" else "bash scripts/install.sh"

# Where set_expert writes; None = the user-level file (~/.codex/orchestrator/orchestrator.toml).
# Tests override.
CONFIG_TOML: Path | None = None
EXAMPLE_TOML = REPO_ROOT / "config" / "orchestrator.example.toml"


def config_toml() -> Path:
    return CONFIG_TOML or user_config_path()


def skill_path(home: Path | None = None, name: str = PLUGIN_NAME) -> Path:
    return (home or codex_home()) / "skills" / name / "SKILL.md"


def _server_name() -> str:
    return load(None).expert.get("mcp_server_name", PLUGIN_NAME)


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


def _plugin_entry(cfg: dict) -> tuple[str, dict] | None:
    plugins = cfg.get("plugins") or {}
    if PLUGIN_ID in plugins:
        return PLUGIN_ID, plugins[PLUGIN_ID] or {}
    for pid, entry in plugins.items():  # same plugin from a renamed/forked marketplace
        if pid.split("@", 1)[0] == PLUGIN_NAME and isinstance(entry, dict):
            return pid, entry
    return None


def _legacy(cfg: dict, home: Path) -> list[str]:
    """Registrations left by versions that were still called "relay"."""
    found = [f"plugin {pid}" for pid in LEGACY_PLUGIN_IDS if pid in (cfg.get("plugins") or {})]
    found += [f"marketplace {m}" for m in LEGACY_MARKETPLACES if m in (cfg.get("marketplaces") or {})]
    if LEGACY_SERVER_NAME in (cfg.get("mcp_servers") or {}):
        found.append(f"[mcp_servers.{LEGACY_SERVER_NAME}]")
    if skill_path(home, "relay").is_file():
        found.append(str(skill_path(home, "relay").parent))
    return found


def status() -> dict:
    """Current switch position and Orchestrator roles. Reads files only."""
    home = codex_home()
    cfg = _read_codex_config(home)
    name = _server_name()
    server = (cfg.get("mcp_servers") or {}).get(name)
    skill = skill_path(home)
    direct = server is not None and skill.is_file()
    server_on = server is not None and server.get("enabled", True) is not False
    skill_on = skill.is_file() and _skill_enabled(cfg, skill)
    plugin = _plugin_entry(cfg)
    plugin_on = plugin is not None and plugin[1].get("enabled", True) is not False
    mode = "both" if (plugin and direct) else "plugin" if plugin else "direct" if direct else None
    approvals = []
    if plugin:
        approvals.append(((plugin[1].get("mcp_servers") or {}).get(name) or {}).get("default_tools_approval_mode"))
    if server is not None:
        approvals.append(server.get("default_tools_approval_mode"))
    if mode == "plugin":
        enabled = plugin_on
    elif mode == "direct":
        enabled = server_on and skill_on
    else:
        enabled = plugin_on and server_on and skill_on
    return {
        "installed": mode is not None,
        "mode": mode,
        "plugin_id": plugin[0] if plugin else None,
        "enabled": mode is not None and enabled,
        "plugin_enabled": plugin_on,
        "server_enabled": server_on,
        "skill_enabled": skill_on,
        # Orchestrator's own tools run without an approval prompt in every thread
        "auto_approve": bool(approvals) and all(a == AUTO_APPROVE for a in approvals),
        "legacy": _legacy(cfg, home),
        "roles": dict(load(None).roles),
        "light_small_tasks": bool(load(None).workflow.get("light_small_tasks", True)),
        "escalation_mode": load(None).expert.get("escalation_mode", "eager"),
        "config_path": str(config_toml()),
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


def _codex_cmd(cmd: list[str] | None) -> list[str]:
    return cmd or codex_cli.resolve_command(load(None).expert.get("codex_command", "auto"))


def set_enabled(on: bool, cmd: list[str] | None = None) -> dict:
    """Switch Orchestrator on or off. Takes effect when Codex Desktop next starts."""
    st = status()
    if not st["installed"]:
        raise RuntimeError(f"Orchestrator is not installed; run {INSTALL_SCRIPT} first")
    edits = []
    if st["mode"] in ("plugin", "both"):
        edits.append({"keyPath": f"plugins.{st['plugin_id']}.enabled", "mergeStrategy": "upsert", "value": on})
    if st["mode"] in ("direct", "both"):
        edits.append({"keyPath": f"mcp_servers.{_server_name()}.enabled", "mergeStrategy": "upsert", "value": on})
    with codex_cli.AppServer(_codex_cmd(cmd)) as srv:
        if st["mode"] in ("direct", "both"):
            srv.request("skills/config/write", {"path": str(skill_path()), "enabled": on})
        srv.request("config/batchWrite", {"edits": edits, "reloadUserConfig": True})
    return status()


AUTO_APPROVE = "approve"  # Codex tool approval modes: auto (Codex default) | prompt | writes | approve


def set_auto_approve(on: bool, cmd: list[str] | None = None) -> dict:
    """Let Orchestrator's own MCP tools run without an approval prompt ("approve"), or go back to
    Codex's default ("auto"). Only this plugin's tools are affected; commands, file edits outside
    the sandbox and other plugins keep their usual approvals. Takes effect when Codex next starts.

    Note: with this on, orchestrator_escalate starts the expert (and uses plan quota) without asking."""
    st = status()
    if not st["installed"]:
        raise RuntimeError(f"Orchestrator is not installed; run {INSTALL_SCRIPT} first")
    mode = AUTO_APPROVE if on else "auto"
    name = _server_name()
    edits = []
    if st["mode"] in ("plugin", "both"):
        edits.append({"keyPath": f"plugins.{st['plugin_id']}.mcp_servers.{name}.default_tools_approval_mode",
                      "mergeStrategy": "upsert", "value": mode})
    if st["mode"] in ("direct", "both"):
        edits.append({"keyPath": f"mcp_servers.{name}.default_tools_approval_mode",
                      "mergeStrategy": "upsert", "value": mode})
    with codex_cli.AppServer(_codex_cmd(cmd)) as srv:
        srv.request("config/batchWrite", {"edits": edits, "reloadUserConfig": True})
    return status()


def install_plugin(source: str | Path = REPO_ROOT, cmd: list[str] | None = None) -> dict:
    """Add `source` (a folder or git URL holding .agents/plugins/marketplace.json) as a Codex
    plugin marketplace and install the orchestrator plugin from it. Running it again refreshes the
    installed copy (Codex copies a local folder into ~/.codex/plugins/cache at install time).
    A plugin installed under the old "relay" names is uninstalled first."""
    with codex_cli.AppServer(_codex_cmd(cmd), timeout=120) as srv:
        _remove_plugins(srv, LEGACY_PLUGIN_IDS, LEGACY_MARKETPLACES)
        added = srv.request("marketplace/add", {"source": str(source)})
        if added.get("marketplaceName") != MARKETPLACE_NAME:
            raise RuntimeError(f"unexpected marketplace name {added.get('marketplaceName')!r}")
        manifest = Path(added["installedRoot"]) / ".agents" / "plugins" / "marketplace.json"
        srv.request("plugin/install", {"pluginName": PLUGIN_NAME, "marketplacePath": str(manifest)})
    return status()


def uninstall_plugin(cmd: list[str] | None = None) -> dict:
    """Uninstall the plugin (Codex removes its cached copy) and forget the marketplace.
    A local source folder is not touched."""
    st = status()
    ids = [st["plugin_id"]] if st["plugin_id"] else []
    with codex_cli.AppServer(_codex_cmd(cmd), timeout=120) as srv:
        _remove_plugins(srv, ids + list(LEGACY_PLUGIN_IDS), (MARKETPLACE_NAME,) + LEGACY_MARKETPLACES)
    return status()


def _remove_plugins(srv, plugin_ids, marketplaces) -> None:
    """Uninstall the given plugins and remove the marketplaces, skipping ones not configured."""
    cfg = _read_codex_config(codex_home())
    for pid in plugin_ids:
        if pid in (cfg.get("plugins") or {}):
            srv.request("plugin/uninstall", {"pluginId": pid})
    for name in marketplaces:
        if name in (cfg.get("marketplaces") or {}):
            srv.request("marketplace/remove", {"marketplaceName": name})
        leftover = codex_home() / "plugins" / "cache" / name
        if leftover.is_dir() and not any(leftover.iterdir()):
            leftover.rmdir()  # Codex removes the plugin's files but leaves this empty folder


# --- Codex Desktop restart --------------------------------------------------------------

_PS_RESTART = r"""
$ErrorActionPreference = 'Stop'
$pkg = Get-AppxPackage -Name 'OpenAI.Codex' | Select-Object -First 1
if (-not $pkg) { Write-Output 'NOT_INSTALLED'; exit 0 }
$loc = $pkg.InstallLocation
function Get-CodexProcs { @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($loc, [StringComparison]::OrdinalIgnoreCase) }) }
$deadline = (Get-Date).AddSeconds(__WAIT__)
while ((Get-CodexProcs).Count -gt 0 -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
if ((Get-CodexProcs).Count -gt 0) { Write-Output 'STILL_RUNNING'; exit 0 }
Start-Sleep -Seconds 1
Start-Process ('shell:AppsFolder\' + $pkg.PackageFamilyName + '!App')
Write-Output 'RESTARTED'
"""


def restart_codex(wait_sec: int = 180) -> str:
    """Wait for the user to quit Codex Desktop (File > Quit), then start it again.

    Closing the window only hides Desktop in the tray, and force-killing it could interrupt its
    own writes, so the quit is left to the user. If Desktop is not running it is simply started.
    Returns "RESTARTED", "STILL_RUNNING" (not quit within wait_sec) or "NOT_INSTALLED".
    """
    if sys.platform != "win32":
        raise RuntimeError("Restart Codex manually on this platform")
    import subprocess
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_RESTART.replace("__WAIT__", str(int(wait_sec)))],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=wait_sec + 60,
        stdin=subprocess.DEVNULL, creationflags=codex_cli.CREATE_NO_WINDOW,
    )
    lines = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
    if not lines:
        raise RuntimeError((out.stderr or "powershell returned nothing").strip()[-500:])
    return lines[-1]


# --- Orchestrator's own files -----------------------------------------------------------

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


def set_expert(model: str, effort: str) -> dict:
    """Change the expert model and reasoning effort in the user-level orchestrator.toml.

    Also updates the optional native `orchestrator_expert` agent so both expert backends agree.
    Read by the orchestrator server at each escalation, so it applies to the next escalation.
    """
    _check(model, effort)
    path = ensure_user_config()
    backup = path.read_bytes()
    try:
        _set_toml_keys(path, "roles", {"expert_model": model, "expert_reasoning_effort": effort})
    except Exception:
        path.write_bytes(backup)
        raise
    agent = codex_home() / "agents" / "orchestrator_expert.toml"
    if agent.is_file():
        _set_toml_keys_top(agent, {"model": model, "model_reasoning_effort": effort})
    return status()


def set_options(light_small_tasks: bool | None = None, escalation_mode: str | None = None) -> dict:
    """Write the light-mode and escalation-mode switches to the user-level orchestrator.toml.

    Escalation mode applies to tasks started afterwards. Light mode is part of the plugin's MCP
    instructions, which Codex reads when it starts, so it takes effect after a Codex restart.
    """
    if escalation_mode is not None and escalation_mode not in ("eager", "balanced"):
        raise ValueError("escalation_mode must be eager or balanced")
    path = ensure_user_config()
    backup = path.read_bytes()
    try:
        if light_small_tasks is not None:
            _set_toml_keys(path, "workflow", {"light_small_tasks": bool(light_small_tasks)})
        if escalation_mode is not None:
            _set_toml_keys(path, "expert", {"escalation_mode": escalation_mode})
    except Exception:
        path.write_bytes(backup)
        raise
    return status()


def last_task_summary(max_threads: int = 60) -> dict | None:
    """The most recently finished orchestrator task among the projects of recent Codex threads.

    Reads only: session logs give the project folders, each project's .relay/tasks gives the tasks.
    """
    from .observe import _events
    from .tools import _usage_lines
    root = codex_home() / "sessions"
    if not root.is_dir():
        return None
    folders: list[Path] = []
    for f in sorted(root.glob("*/*/*/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:max_threads]:
        for e in _events(f):
            if e.get("type") == "session_meta":
                cwd = (e.get("payload") or {}).get("cwd")
                if cwd and Path(cwd) not in folders:
                    folders.append(Path(cwd))
            break
    best = None
    for ws in folders:
        for st_file in (ws / ".relay" / "tasks").glob("*/state.json") if (ws / ".relay" / "tasks").is_dir() else []:
            try:
                st = json.loads(st_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            at = (st.get("finish") or {}).get("at")
            if st.get("status") == "finished" and at and (best is None or at > best[0]):
                best = (at, ws, st)
    if best is None:
        return None
    at, ws, st = best
    return {"workspace": str(ws), "task_id": st["task_id"], "goal": st.get("goal"), "finished_at": at,
            "outcome": (st.get("finish") or {}).get("outcome"), "usage_lines": _usage_lines(st),
            "report_path": str(ws / ".relay" / "tasks" / st["task_id"] / "REPORT.md")}


def ensure_user_config() -> Path:
    """Create the user-level orchestrator.toml if missing: from an older relay.toml when there
    is one (so existing settings carry over; renamed values are updated), else from the example."""
    path = config_toml()
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    old = next((p for p in legacy_config_paths() if p.is_file()), None)
    shutil.copyfile(old or EXAMPLE_TOML, path)
    if old:
        with path.open("rb") as fh:
            expert = tomllib.load(fh).get("expert") or {}
        fixes = {}
        if expert.get("mcp_server_name") == LEGACY_SERVER_NAME:
            fixes["mcp_server_name"] = PLUGIN_NAME
        if expert.get("native_agent_type") == "relay_expert":
            fixes["native_agent_type"] = "orchestrator_expert"
        if fixes:
            _set_toml_keys(path, "expert", fixes)
    return path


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


def main(argv: list[str] | None = None) -> int:
    """`python -m relay.settings status | install-plugin [source] | uninstall-plugin | init-config
    | set-expert <model> <effort> | auto-approve on|off | light on|off | escalation eager|balanced
    | last-task`"""
    args = sys.argv[1:] if argv is None else argv
    commands = ("status", "install-plugin", "uninstall-plugin", "init-config", "set-expert", "auto-approve",
                "light", "escalation", "last-task")
    if (not args or args[0] not in commands or (args[0] == "set-expert" and len(args) != 3)
            or (args[0] in ("auto-approve", "light") and (len(args) != 2 or args[1] not in ("on", "off")))
            or (args[0] == "escalation" and (len(args) != 2 or args[1] not in ("eager", "balanced")))):
        print(main.__doc__)
        return 2
    if args[0] == "set-expert":
        out = set_expert(args[1], args[2])
    elif args[0] == "auto-approve":
        out = set_auto_approve(args[1] == "on")
    elif args[0] == "light":
        out = set_options(light_small_tasks=args[1] == "on")
    elif args[0] == "escalation":
        out = set_options(escalation_mode=args[1])
    elif args[0] == "last-task":
        out = last_task_summary()
    elif args[0] == "install-plugin":
        out = install_plugin(args[1] if len(args) > 1 else REPO_ROOT)
    elif args[0] == "uninstall-plugin":
        out = uninstall_plugin()
    elif args[0] == "init-config":
        out = {"config_path": str(ensure_user_config())}
    else:
        out = status()
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
