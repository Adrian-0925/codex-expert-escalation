"""Run the expert role as a separate `codex exec` process (backend "exec")."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .codex_cli import CREATE_NO_WINDOW
from .config import PLUGIN_ID, running_plugin_id

SCHEMA = Path(__file__).resolve().parent / "schemas" / "expert_result.schema.json"


def build_command(codex: list[str], cfg, workspace: str, deliverable: str, last_msg: Path) -> list[str]:
    ex = cfg.expert
    sandbox = ex["sandbox_for_patch"] if deliverable == "patch" else ex["sandbox_for_advice"]
    server = ex.get("mcp_server_name") or "orchestrator"
    cmd = codex + [
        "exec", "--json",
        "-m", cfg.roles["expert_model"],
        "-c", f'model_reasoning_effort="{cfg.roles["expert_reasoning_effort"]}"',
        "-s", sandbox,
        # exec cannot show approval prompts; make that explicit so out-of-sandbox actions fail
        # back to the model instead of waiting.
        "-c", 'approval_policy="never"',
        "-C", workspace,
        "--skip-git-repo-check",
        "--output-schema", str(SCHEMA),
        "-o", str(last_msg),
        # The expert must not reach this server again (no recursive escalation) and must
        # not fan out into more agents.
        # A bare `enabled=false` on an unconfigured server is an invalid table ("invalid
        # transport"), so a placeholder command is pinned too; it is never started.
        "-c", f'mcp_servers.{server}.command="orchestrator-disabled-for-expert"',
        "-c", f"mcp_servers.{server}.enabled=false",
        # Installed as a Codex plugin, the plugin also brings the orchestrator skill; switch the whole
        # plugin off. Codex's -c parser wants this key unquoted (a quoted id is not matched).
        "-c", f"plugins.{running_plugin_id() or PLUGIN_ID}.enabled=false",
        "-c", "agents.enabled=false",
    ]
    if not ex.get("persist_sessions", False):
        cmd.append("--ephemeral")
    cmd += [str(a) for a in ex.get("extra_args", [])]
    cmd.append("-")  # prompt from stdin
    return cmd


def _kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                       capture_output=True, creationflags=CREATE_NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass  # The process group already exited.


def parse_events(lines: list[str]) -> dict:
    """Pull usage, thread id, last agent message and errors out of `codex exec --json` output."""
    usage = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0,
             "reasoning_output_tokens": 0}
    seen_usage = False
    info: dict = {"thread_id": None, "last_agent_message": None, "errors": [], "turns": 0,
                  "commands": 0, "file_changes": 0}
    for line in lines:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type", "")
        if t == "thread.started":
            info["thread_id"] = ev.get("thread_id")
        elif t == "turn.completed":
            info["turns"] += 1
            u = ev.get("usage") or {}
            for k in usage:
                if isinstance(u.get(k), int):
                    usage[k] += u[k]
                    seen_usage = True
        elif t in ("turn.failed", "error"):
            err = ev.get("error") or ev.get("message") or ev
            msg = err.get("message") if isinstance(err, dict) else str(err)
            if msg not in info["errors"]:
                info["errors"].append(msg)
        elif t == "item.completed":
            item = ev.get("item") or {}
            it = item.get("type") or item.get("item_type")
            if it == "agent_message":
                info["last_agent_message"] = item.get("text")
            elif it == "command_execution":
                info["commands"] += 1
            elif it == "file_change":
                info["file_changes"] += 1
    info["usage"] = usage if seen_usage else None
    return info


def run(codex: list[str], cfg, workspace: str, prompt: str, deliverable: str,
        out_dir: Path, esc_id: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    events_path = out_dir / f"{esc_id}-events.jsonl"
    last_msg = out_dir / f"{esc_id}-last-message.json"
    stderr_path = out_dir / f"{esc_id}-stderr.log"
    cmd = build_command(codex, cfg, workspace, deliverable, last_msg)
    timeout = int(cfg.budget.get("expert_timeout_sec", 1200))
    env = dict(os.environ)
    env["RELAY_ROLE"] = "expert"
    started = time.monotonic()
    timed_out = False
    with events_path.open("w", encoding="utf-8") as ev_fh, stderr_path.open("w", encoding="utf-8") as err_fh:
        proc = subprocess.Popen(
            cmd, cwd=workspace, stdin=subprocess.PIPE, stdout=ev_fh, stderr=err_fh,
            text=True, encoding="utf-8", errors="replace", env=env,
            creationflags=CREATE_NO_WINDOW, start_new_session=sys.platform != "win32",
        )
        try:
            proc.stdin.write(prompt)
            proc.stdin.close()
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
            proc.wait(timeout=30)
    elapsed = round(time.monotonic() - started, 1)
    lines = events_path.read_text(encoding="utf-8", errors="replace").splitlines()
    info = parse_events(lines)
    result = None
    raw = None
    if last_msg.is_file():
        raw = last_msg.read_text(encoding="utf-8", errors="replace").strip()
    raw = raw or info.get("last_agent_message")
    if raw:
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            result = None
    return {
        "command": [Path(cmd[0]).name] + cmd[1:-1],  # argv without the absolute binary path
        "exit_code": proc.returncode,
        "timed_out": timed_out,
        "seconds": elapsed,
        "thread_id": info["thread_id"],
        "usage": info["usage"],
        "turns": info["turns"],
        "commands_run": info["commands"],
        "file_change_items": info["file_changes"],
        "errors": info["errors"][-5:],
        "result": result,
        "raw_final_message": None if result else (raw or "")[:4000],
        "events_path": str(events_path),
        "stderr_tail": stderr_path.read_text(encoding="utf-8", errors="replace")[-2000:],
    }
