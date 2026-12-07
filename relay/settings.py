"""Relay on/off switch, plugin install and the expert model, used by the control panel
(relay_panel.pyw) and scripts/install.ps1.

Codex's own config file is never edited as text here: every change to it goes through the
documented `codex app-server` requests (`config/batchWrite`, `skills/config/write`,
`marketplace/add`, `plugin/install`, `plugin/uninstall`, `marketplace/remove`), the same
writer Codex Desktop uses. Only Relay's own files (its relay.toml and the optional
relay_expert agent) are edited directly.

Relay is registered in one of two ways:
  plugin (default) -> [plugins."relay@codex-relay"]; the plugin brings the MCP server and skill.
                      Its switch is also in Codex Settings > Plugins.
  direct (older)   -> [mcp_servers.relay] plus a copy of the skill in ~/.codex/skills/relay.
What the switch here does:
  plugin -> plugins."relay@codex-relay".enabled = on
  direct -> mcp_servers.<name>.enabled = on, relay skill enabled/disabled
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
import tomllib
from pathlib import Path

from . import codex_cli
from .config import MARKETPLACE_NAME, PLUGIN_ID, PLUGIN_NAME, REPO_ROOT, codex_home, load, user_config_path

EFFORTS = ["low", "medium", "high", "xhigh", "max", "ultra"]
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,80}$")

# Where set_expert writes; None = the user-level file (~/.codex/relay/relay.toml). Tests override.
RELAY_TOML: Path | None = None
LEGACY_TOML = REPO_ROOT / "config" / "relay.toml"
EXAMPLE_TOML = REPO_ROOT / "config" / "relay.example.toml"


def relay_toml() -> Path:
    return RELAY_TOML or user_config_path()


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


def _plugin_entry(cfg: dict) -> tuple[str, dict] | None:
    plugins = cfg.get("plugins") or {}
    if PLUGIN_ID in plugins:
        return PLUGIN_ID, plugins[PLUGIN_ID] or {}
    for pid, entry in plugins.items():  # same plugin from a renamed/forked marketplace
        if pid.split("@", 1)[0] == PLUGIN_NAME and isinstance(entry, dict):
            return pid, entry
    return None


def status() -> dict:
    """Current switch position and Relay roles. Reads files only."""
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
        "roles": dict(load(None).roles),
        "config_path": str(relay_toml()),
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
    """Switch Relay on or off. Takes effect when Codex Desktop next starts."""
    st = status()
    if not st["installed"]:
        raise RuntimeError("Relay is not installed; run scripts\\install.ps1 first")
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


def install_plugin(source: str | Path = REPO_ROOT, cmd: list[str] | None = None) -> dict:
    """Add `source` (a folder or git URL holding .agents/plugins/marketplace.json) as a Codex
    plugin marketplace and install the relay plugin from it. Running it again refreshes the
    installed copy (Codex copies a local folder into ~/.codex/plugins/cache at install time)."""
    with codex_cli.AppServer(_codex_cmd(cmd), timeout=120) as srv:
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
    with codex_cli.AppServer(_codex_cmd(cmd), timeout=120) as srv:
        if st["plugin_id"]:
            srv.request("plugin/uninstall", {"pluginId": st["plugin_id"]})
        try:
            srv.request("marketplace/remove", {"marketplaceName": MARKETPLACE_NAME})
        except RuntimeError:
            pass  # not added (e.g. installed from another marketplace)
    leftover = codex_home() / "plugins" / "cache" / MARKETPLACE_NAME
    if leftover.is_dir() and not any(leftover.iterdir()):
        leftover.rmdir()  # Codex removes the plugin's files but leaves this empty folder
    return status()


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


def set_expert(model: str, effort: str) -> dict:
    """Change the expert model and reasoning effort in Relay's user-level relay.toml.

    Also updates the optional native `relay_expert` agent so both expert backends agree.
    Read by the relay server at each escalation, so it applies to the next escalation.
    """
    _check(model, effort)
    path = ensure_user_config()
    backup = path.read_bytes()
    try:
        _set_toml_keys(path, "roles", {"expert_model": model, "expert_reasoning_effort": effort})
    except Exception:
        path.write_bytes(backup)
        raise
    agent = codex_home() / "agents" / "relay_expert.toml"
    if agent.is_file():
        _set_toml_keys_top(agent, {"model": model, "model_reasoning_effort": effort})
    return status()


def ensure_user_config() -> Path:
    """Create the user-level relay.toml if missing: from an older in-repo config/relay.toml
    when there is one (so existing settings carry over), else from the example."""
    path = relay_toml()
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(LEGACY_TOML if LEGACY_TOML.is_file() else EXAMPLE_TOML, path)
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
    """`python -m relay.settings status|install-plugin [source]|uninstall-plugin|init-config`"""
    import sys
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in ("status", "install-plugin", "uninstall-plugin", "init-config"):
        print(main.__doc__)
        return 2
    if args[0] == "install-plugin":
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
