"""Plugin-mode install and uninstall for the POSIX scripts."""

import argparse
import json
import os
import re
import shutil
import sys
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

if sys.version_info < (3, 11):
    sys.exit("Python 3.11+ is required. Put a supported python3 on PATH.")

import tomllib

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from relay import codex_cli, settings
from relay.config import (LEGACY_MARKETPLACES, LEGACY_PLUGIN_IDS, MARKETPLACE_NAME, PLUGIN_ID,
                          codex_home, load, user_config_path)

DIRECT_NAMES = ("orchestrator", "relay")
MCP_HEADER = re.compile(
    r"""^\s*\[\[?\s*["']?mcp_servers["']?\s*\.\s*["']?(orchestrator|relay)["']?\s*(?:\.|\])"""
)
SKILL_HEADER = re.compile(r"""^\s*\[\[\s*["']?skills["']?\s*\.\s*["']?config["']?\s*\]\]""")
MARKER = ".orchestrator-posix-source"


def without_direct_registration(text: str, skills: list[Path]) -> str:
    """Drop the old installer tables while retaining the rest of config.toml verbatim."""
    cfg = tomllib.loads(text)
    skill_files = {str(skill / "SKILL.md") for skill in skills}

    def ours(entry: dict) -> bool:
        return entry.get("path") in skill_files

    servers = cfg.get("mcp_servers", {})
    skill_config = cfg.get("skills", {}).get("config", [])
    if not (any(name in servers for name in DIRECT_NAMES) or any(map(ours, skill_config))):
        return text

    def keep(block: str) -> bool:
        if MCP_HEADER.match(block):
            return False
        if SKILL_HEADER.match(block):
            return not ours(tomllib.loads(block)["skills"]["config"][0])
        return True

    blocks = re.split(r"(?m)(?=^[ \t]*\[\[?[^\n]+?\]\]?[ \t]*(?:#[^\n]*)?\r?$)", text)
    revised = "".join(block for block in blocks if keep(block))
    expected = tomllib.loads(text)
    for name in DIRECT_NAMES:
        expected.get("mcp_servers", {}).pop(name, None)
    if any(map(ours, skill_config)):
        expected["skills"]["config"] = [entry for entry in skill_config if not ours(entry)]
    # Refuse to write if the original used a layout we could not edit safely.
    actual = tomllib.loads(revised)
    for data in (actual, expected):
        if data.get("mcp_servers") == {}:
            data.pop("mcp_servers")
        if data.get("skills", {}).get("config") == []:
            del data["skills"]["config"]
        if data.get("skills") == {}:
            data.pop("skills")
    if actual != expected:
        raise ValueError("Cannot safely remove older Orchestrator tables from config.toml.")
    return revised


def stage_plugin(destination: Path) -> None:
    """Build a local marketplace with the interpreter available to the installer."""
    for name in (".codex-plugin", "assets", "relay", "skill"):
        shutil.copytree(REPO / name, destination / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in (".agents/plugins/marketplace.json", "config/orchestrator.example.toml",
                 "orchestrator_mcp.py", "orchestrator_run.py", "LICENSE"):
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / name, target)
    mcp = json.loads((REPO / ".mcp.json").read_text(encoding="utf-8"))
    mcp["mcpServers"]["orchestrator"]["command"] = sys.executable
    (destination / ".mcp.json").write_text(json.dumps(mcp, indent=2) + "\n", encoding="utf-8")
    (destination / MARKER).touch()


def exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def move_aside(path: Path, backup: Path, rollback: ExitStack) -> None:
    if exists(path):
        path.rename(backup)
        rollback.callback(backup.rename, path)


def restore_config(backup: Path, config_path: Path) -> None:
    shutil.copy2(backup, config_path)
    print(f"Restored {config_path} from {backup}", file=sys.stderr)


def setup(action: str, dry_run: bool, with_native_agent: bool) -> None:
    home = codex_home().resolve()
    os.environ["CODEX_HOME"] = str(home)
    config_path = home / "config.toml"
    installing = action == "install"
    if installing and not config_path.is_file():
        raise FileNotFoundError(f"Codex config not found at {config_path}. Start Codex once first.")
    text = config_path.read_bytes().decode("utf-8") if config_path.is_file() else ""
    cfg = tomllib.loads(text)
    skills = [home / "skills" / name for name in DIRECT_NAMES]
    revised = without_direct_registration(text, skills)
    marketplaces = cfg.get("marketplaces", {})
    has_plugin = (settings._plugin_entry(cfg) is not None
                  or any(pid in cfg.get("plugins", {}) for pid in LEGACY_PLUGIN_IDS)
                  or any(name in marketplaces for name in (MARKETPLACE_NAME, *LEGACY_MARKETPLACES)))
    cmd = None
    if installing or has_plugin:
        cmd = codex_cli.resolve_command(load(None).expert.get("codex_command", "auto"))

    source = home / "orchestrator" / "local-marketplace"
    managed_source = not source.is_symlink() and (source / MARKER).is_file()
    if installing and exists(source) and not managed_source:
        raise ValueError(f"Cannot replace the existing directory at {source}.")
    agents = home / "agents"
    old_agent = agents / "relay_expert.toml"
    agent = agents / "orchestrator_expert.toml"
    install_agent = installing and (with_native_agent or exists(old_agent) or exists(agent))
    settings_path = user_config_path()

    print(f"Codex home: {home}\nPython: {sys.executable}\nCodex CLI: {cmd[0] if cmd else '(not needed)'}")
    if dry_run:
        if config_path.is_file() and (installing or has_plugin or revised != text):
            print(f"[dry-run] Would back up {config_path}")
        if revised != text or any(map(exists, skills)):
            print("[dry-run] Would remove the older direct registration")
        if installing:
            print(f"[dry-run] Would install the plugin from {source} and initialize {settings_path} if missing")
            if install_agent:
                print(f"[dry-run] Would install the native agent at {agent}")
        elif has_plugin or managed_source or exists(agent) or exists(old_agent):
            print("[dry-run] Would uninstall the plugin and remove its local source and native agent if present")
        return
    if not (installing or has_plugin or revised != text or managed_source
            or any(map(exists, [*skills, agent, old_agent]))):
        print("Orchestrator is not installed.")
        return

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    suffix = "backup" if installing else "uninstall-backup"
    with TemporaryDirectory(prefix=".orchestrator-", dir=home) as folder, ExitStack() as rollback:
        work = Path(folder)
        if installing:
            stage_plugin(work / "new-source")
        if config_path.is_file() and (installing or has_plugin or revised != text):
            backup = config_path.with_name(f"config.toml.orchestrator-{suffix}-{stamp}")
            shutil.copy2(config_path, backup)
            print(f"Backed up {config_path} to {backup}")
            rollback.callback(restore_config, backup, config_path)
        if revised != text:
            new_config = work / "config.toml"
            shutil.copy2(config_path, new_config)
            new_config.write_bytes(revised.encode("utf-8"))
            new_config.replace(config_path.resolve())
        for skill in skills:
            move_aside(skill, work / skill.name, rollback)
        if installing:
            if managed_source:
                move_aside(source, work / "old-source", rollback)
            source.parent.mkdir(parents=True, exist_ok=True)
            (work / "new-source").rename(source)
            rollback.callback(shutil.rmtree, source)
            # Codex rejects adding the same marketplace name from a different source.
            existing = marketplaces.get(MARKETPLACE_NAME)
            if existing and existing.get("source") != str(source):
                with codex_cli.AppServer(cmd, timeout=120) as server:
                    server.request("marketplace/remove", {"marketplaceName": MARKETPLACE_NAME})
            if not exists(settings_path):
                rollback.callback(settings_path.unlink, missing_ok=True)
            settings.ensure_user_config()
            if install_agent:
                agents.mkdir(parents=True, exist_ok=True)
                new_agent = work / agent.name
                shutil.copyfile(REPO / "agents" / agent.name, new_agent)
                roles = load(None).roles
                settings._set_toml_keys_top(new_agent, {"model": roles["expert_model"],
                                                        "model_reasoning_effort": roles["expert_reasoning_effort"]})
                if not agent.is_file() or agent.read_bytes() != new_agent.read_bytes():
                    move_aside(agent, agent.with_name(f"{agent.name}.bak-{stamp}"), rollback)
                    new_agent.rename(agent)
                    rollback.callback(agent.unlink)
                move_aside(old_agent, old_agent.with_name(f"{old_agent.name}.bak-{stamp}"), rollback)
            settings.main(["install-plugin", str(source)])
        else:
            for path in (agent, old_agent):
                move_aside(path, work / path.name, rollback)
            if has_plugin:
                settings.main(["uninstall-plugin"])
            if managed_source:
                move_aside(source, work / "old-source", rollback)
        rollback.pop_all()
    if installing:
        print(f"Installed {PLUGIN_ID}. Settings: {settings_path}")
    else:
        print(f"Uninstalled {PLUGIN_ID}. Kept settings and task records.")
    print("Restart Codex to pick up the changes.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--dry-run", action="store_true", help="show planned changes without applying them")
    parser.add_argument("--with-native-agent", action="store_true", help="also install the native expert agent")
    args = parser.parse_args()
    if args.action == "uninstall" and args.with_native_agent:
        parser.error("--with-native-agent is only valid for install")
    try:
        setup(args.action, args.dry_run, args.with_native_agent)
    except Exception as exc:
        print(f"{args.action} failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
