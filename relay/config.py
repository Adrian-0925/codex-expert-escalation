"""Configuration loading. Role names, not model names, are what the code uses."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Plugin identity: .agents/plugins/marketplace.json names the marketplace, .codex-plugin/plugin.json
# names the plugin. Codex refers to an installed plugin as "<plugin>@<marketplace>".
PLUGIN_NAME = "orchestrator"
MARKETPLACE_NAME = "codex-orchestrator"
PLUGIN_ID = f"{PLUGIN_NAME}@{MARKETPLACE_NAME}"
# Names used before the rename to "orchestrator" (0.2.0 and earlier); install.ps1 migrates them.
LEGACY_PLUGIN_IDS = ("relay@codex-relay",)
LEGACY_MARKETPLACES = ("codex-relay",)
LEGACY_SERVER_NAME = "relay"


def codex_home() -> Path:
    env = os.environ.get("CODEX_HOME")
    return Path(env) if env else Path.home() / ".codex"


def user_config_path() -> Path:
    """Orchestrator's user-level settings. Lives outside the code so a plugin update (which
    replaces the installed copy under ~/.codex/plugins/cache) does not lose them."""
    return codex_home() / "orchestrator" / "orchestrator.toml"


def legacy_config_paths() -> list[Path]:
    """Where older versions kept the same settings: 0.2.0's user-level file, then the repo."""
    return [codex_home() / "relay" / "relay.toml", REPO_ROOT / "config" / "relay.toml"]


def running_plugin_id() -> str | None:
    """`<plugin>@<marketplace>` when this code runs from Codex's plugin cache
    (<codex home>/plugins/cache/<marketplace>/<plugin>/<version>), else None."""
    parts = REPO_ROOT.parts
    if len(parts) >= 5 and parts[-5].lower() == "plugins" and parts[-4].lower() == "cache":
        return f"{parts[-2]}@{parts[-3]}"
    return None

DEFAULTS: dict = {
    "roles": {
        # The executor is the Codex Desktop thread itself; the model is chosen in the
        # Desktop model picker. This value is what the user *intends* to run there and
        # is reported back so the thread can check it. It is not enforced.
        "executor_model": "gpt-6.2-sol",
        "executor_reasoning_effort": "medium",
        "expert_model": "gpt-6.2-astra",
        "expert_reasoning_effort": "max",
        # Weakest to strongest. Used only when the thread and the expert run different
        # models: escalation is skipped when the thread's model ranks at or above the expert's.
        # Same model: the reasoning efforts are compared instead.
        "model_order": ["gpt-6.2-sol", "gpt-6.2-astra"],
    },
    "budget": {
        "max_escalations_per_task": 2,
        "max_failed_verifications_per_step": 2,
        "max_records_per_task": 200,
        "expert_timeout_sec": 1200,
    },
    "expert": {
        # "exec": the MCP server runs `codex exec` for the expert (model/effort pinned by flags,
        #         exact token usage from the JSON event stream).
        # "native": the Desktop thread spawns the custom agent `orchestrator_expert` itself and reports
        #         the result back with orchestrator_handback.
        "backend": "exec",
        # "auto" = newest Desktop-bundled codex.exe, then `codex` on PATH. Can be a list.
        "codex_command": "auto",
        "sandbox_for_patch": "workspace-write",
        "sandbox_for_advice": "read-only",
        "persist_sessions": False,
        "native_agent_type": "orchestrator_expert",
        # Name under which this server is registered in config.toml; disabled for the expert.
        "mcp_server_name": "orchestrator",
        # Skip an escalation when the Desktop thread already runs a model/effort at least as
        # strong as the expert (read from Codex: thread/read or thread/list, read-only).
        "require_stronger_than_thread": True,
        # "eager": hand hard parts to the expert before trying them, and escalate on the first
        #          real failed verification. "balanced": try first, escalate after two failures
        #          or when a step clearly needs it. The escalation budget applies either way.
        "escalation_mode": "eager",
        "extra_args": [],
    },
    "context": {
        "max_diff_chars": 20000,
        "max_evidence_chars": 4000,
    },
    "workflow": {
        # Small changes (one or two files, nothing hard) skip the task ledger: the thread only runs
        # tests through the run wrapper. Saves the start/finish requests and the skill read.
        "light_small_tasks": True,
        # Raw run logs (.relay/runs) are deleted when older than run_log_keep_days AND not among the
        # newest run_log_keep_runs AND not part of the active task.
        "run_log_keep_runs": 50,
        "run_log_keep_days": 14,
    },
    "usage": {
        # Read ChatGPT plan rate-limit percentages through `codex app-server`
        # (account/rateLimits/read). Costs no model tokens.
        "read_rate_limits": True,
        "rate_limit_timeout_sec": 20,
    },
}


@dataclass
class Config:
    roles: dict = field(default_factory=dict)
    budget: dict = field(default_factory=dict)
    expert: dict = field(default_factory=dict)
    context: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)
    workflow: dict = field(default_factory=dict)
    source: str = "defaults"

    def to_public(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}


def _merge(base: dict, over: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def candidate_paths(workspace: str | None) -> list[Path]:
    paths = []
    env = os.environ.get("RELAY_CONFIG")
    if env:
        paths.append(Path(env))
    if workspace:
        paths.append(Path(workspace) / ".relay" / "relay.toml")
    paths.append(user_config_path())
    # Older installs kept it elsewhere; still read so nothing changes until the next save.
    paths.extend(legacy_config_paths())
    return paths


# Values written by versions before the rename; they name things that no longer exist.
_RENAMED = {"native_agent_type": {"relay_expert": "orchestrator_expert"},
            "mcp_server_name": {LEGACY_SERVER_NAME: "orchestrator"}}


def load(workspace: str | None = None) -> Config:
    data = DEFAULTS
    source = "defaults"
    for p in candidate_paths(workspace):
        if p.is_file():
            with p.open("rb") as fh:
                data = _merge(DEFAULTS, tomllib.load(fh))
            source = str(p)
            break
    for key, renames in _RENAMED.items():
        data["expert"][key] = renames.get(data["expert"][key], data["expert"][key])
    return Config(
        roles=data["roles"],
        budget=data["budget"],
        expert=data["expert"],
        context=data["context"],
        usage=data["usage"],
        workflow=data["workflow"],
        source=source,
    )
