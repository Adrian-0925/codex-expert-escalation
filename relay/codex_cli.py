"""Locate the codex binary and talk to it (version, app-server requests)."""

from __future__ import annotations

import json
import os
import queue
import shlex
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from . import __version__

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def python_script_command(path: Path) -> str:
    """Shell command for a Python entry point shipped with the plugin."""
    if sys.platform == "win32":
        return f'python -X utf8 "{path}"'
    return shlex.join([sys.executable, "-X", "utf8", str(path)])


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
    local = os.environ.get("LOCALAPPDATA") if sys.platform == "win32" else None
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
        return [found if sys.platform == "win32" else os.path.abspath(found)]
    if sys.platform == "darwin":
        # https://learn.chatgpt.com/docs/reference/troubleshooting
        bundled = shutil.which("/Applications/Codex.app/Contents/Resources/codex")
        if bundled:
            return [bundled]
    raise FileNotFoundError("codex binary not found; set expert.codex_command in orchestrator.toml")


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


class AppServer:
    """Minimal client for `codex app-server` (newline-delimited JSON-RPC over stdio).

    Used only for local, documented requests: rate limits, the model catalog and config writes.
    None of them calls a model. Use as a context manager; the process is killed on exit.
    """

    def __init__(self, cmd: list[str], timeout: float = 20, env: dict | None = None):
        self.timeout = timeout
        self._next = 0
        self.proc = subprocess.Popen(
            cmd + ["app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW, env=env,
        )
        self._lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.proc.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def _send(self, obj):
        self.proc.stdin.write(json.dumps(obj) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params=None) -> dict:
        """Send one request and return its `result`; raise RuntimeError on a JSON-RPC error."""
        self._next += 1
        req_id = self._next
        self._send({"id": req_id, "method": method, "params": params})
        while True:
            line = self._lines.get(timeout=self.timeout)
            if line is None:
                raise RuntimeError("app-server exited")
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("id") != req_id:
                continue
            if "error" in msg:
                err = msg["error"]
                raise RuntimeError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
            return msg.get("result") or {}

    def __enter__(self):
        try:
            self.request("initialize", {"clientInfo": {"name": "codex-orchestrator", "version": __version__}})
            self._send({"method": "initialized"})
        except BaseException:
            self.close()  # __exit__ does not run when __enter__ fails
            raise
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self) -> None:
        for step in (self.proc.kill, lambda: self.proc.wait(timeout=10),
                     self.proc.stdin.close, self.proc.stdout.close):
            try:
                step()
            except Exception:  # noqa: BLE001 - best-effort cleanup of a helper process
                pass


def read_rate_limits(cmd: list[str], timeout: float = 20) -> dict:
    """Ask `codex app-server` for the ChatGPT plan rate limits. No model call is made."""
    try:
        with AppServer(cmd, timeout) as srv:
            return _summarise_limits(srv.request("account/rateLimits/read"))
    except Exception as exc:  # noqa: BLE001
        msg = str(exc) if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {exc}"
        return {"error": msg}
