"""Locate the codex binary and talk to it (version, app-server rate limits)."""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def resolve_command(setting) -> list[str]:
    """Return the argv prefix used to run codex.

    Desktop updates put a new codex.exe under %LOCALAPPDATA%\\OpenAI\\Codex\\bin\\<hash>\\, so the
    path is resolved at call time instead of being written into config.
    """
    env = os.environ.get("RELAY_CODEX_COMMAND")
    if env:
        return json.loads(env) if env.strip().startswith("[") else [env]
    if isinstance(setting, list) and setting:
        return [str(x) for x in setting]
    if isinstance(setting, str) and setting and setting != "auto":
        return [setting]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        bins = sorted(
            Path(local, "OpenAI", "Codex", "bin").glob("*/codex.exe"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if bins:
            return [str(bins[0])]
    found = shutil.which("codex")
    if found:
        return [found]
    raise FileNotFoundError("codex binary not found; set expert.codex_command in relay.toml")


def version(cmd: list[str]) -> str:
    try:
        out = subprocess.run(
            cmd + ["--version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
            encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW,
        )
        return (out.stdout or out.stderr).strip()
    except Exception as exc:  # noqa: BLE001
        return f"unknown ({exc})"


def _summarise_limits(result: dict) -> dict:
    rl = result.get("rateLimits") or {}

    def window(w):
        if not w:
            return None
        return {
            "used_percent": w.get("usedPercent"),
            "window_minutes": w.get("windowDurationMins"),
            "resets_at": w.get("resetsAt"),
        }

    # Only plan-level numbers are kept; account ids and credit ids are dropped on purpose.
    return {
        "plan_type": rl.get("planType"),
        "ordinary_usage_allowed": result.get("ordinaryUsageAllowed"),
        "limit_reached": rl.get("rateLimitReachedType"),
        "primary": window(rl.get("primary")),
        "secondary": window(rl.get("secondary")),
    }


def read_rate_limits(cmd: list[str], timeout: float = 20) -> dict:
    """Ask `codex app-server` for the ChatGPT plan rate limits. No model call is made."""
    proc = subprocess.Popen(
        cmd + ["app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    lines: queue.Queue = queue.Queue()

    def pump():
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()

    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    def wait(req_id):
        while True:
            line = lines.get(timeout=timeout)
            if line is None:
                raise RuntimeError("app-server exited")
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == req_id:
                return msg

    try:
        send({"id": 1, "method": "initialize",
              "params": {"clientInfo": {"name": "codex-relay", "version": "0.1.0"}}})
        wait(1)
        send({"method": "initialized"})
        send({"id": 2, "method": "account/rateLimits/read", "params": None})
        msg = wait(2)
        if "error" in msg:
            return {"error": msg["error"].get("message", str(msg["error"]))}
        return _summarise_limits(msg.get("result") or {})
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        try:
            proc.kill()
            proc.wait(timeout=10)
            proc.stdin.close()
            proc.stdout.close()
        except Exception:  # noqa: BLE001
            pass
