"""Stand-in for the codex binary in offline tests. Makes no network or model calls.

Behaviour is driven by environment variables:
  FAKE_QUOTA=reached          app-server reports the rate limit as reached
  FAKE_EXPERT_MODE=solve|sleep|garbage|blocked
  FAKE_EXPERT_EDIT=path::text  file the "expert" writes (relative to -C)
  FAKE_ARGV_LOG=path           append argv + prompt length as JSON
  FAKE_APPSERVER_LOG=path      append app-server requests (method + params) as JSON
  FAKE_THREAD=model/effort     thread/list and thread/read report one Desktop thread running this
"""

import json
import os
import sys
import time


def app_server():
    reached = os.environ.get("FAKE_QUOTA") == "reached"
    for line in sys.stdin:
        msg = json.loads(line)
        if msg.get("method") == "initialize":
            print(json.dumps({"id": msg["id"], "result": {"userAgent": "fake"}}), flush=True)
        elif msg.get("method") in ("config/batchWrite", "skills/config/write", "model/list", "marketplace/add",
                                   "plugin/install", "plugin/uninstall", "marketplace/remove"):
            log = os.environ.get("FAKE_APPSERVER_LOG")
            if log:
                with open(log, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"method": msg["method"], "params": msg.get("params")}) + "\n")
            result = {"status": "ok"}
            if msg["method"] == "model/list":
                result = {"data": [
                    {"model": "m-small", "displayName": "M Small", "hidden": False, "isDefault": True,
                     "supportedReasoningEfforts": [{"reasoningEffort": "low"}, {"reasoningEffort": "medium"}]},
                    {"model": "m-hidden", "displayName": "Hidden", "hidden": True},
                    {"model": "m-big", "displayName": "M Big", "hidden": False,
                     "supportedReasoningEfforts": [{"reasoningEffort": "high"}, {"reasoningEffort": "xhigh"}]},
                ], "nextCursor": None}
            elif msg["method"] == "marketplace/add":
                result = {"marketplaceName": "codex-orchestrator", "installedRoot": msg["params"]["source"],
                          "alreadyAdded": False}
            print(json.dumps({"id": msg["id"], "result": result}), flush=True)
        elif msg.get("method") == "account/rateLimits/read":
            print(json.dumps({"id": msg["id"], "result": {
                "ordinaryUsageAllowed": not reached,
                "rateLimits": {"planType": "test", "rateLimitReachedType": "rate_limit_reached" if reached else None,
                               "primary": {"usedPercent": 100 if reached else 42, "windowDurationMins": 10080,
                                           "resetsAt": 1},
                               "secondary": None}}}), flush=True)
        elif msg.get("method") in ("thread/list", "thread/read"):
            spec = os.environ.get("FAKE_THREAD")
            params = msg.get("params") or {}
            thread = None
            if spec:
                model, _, effort = spec.partition("/")
                thread = {"id": params.get("threadId") or "t-fake", "cwd": params.get("cwd") or os.getcwd(),
                          "model": model, "reasoningEffort": effort or None, "updatedAt": 1,
                          "parentThreadId": None, "agentRole": None}
            result = ({"data": [thread] if thread else [], "nextCursor": None} if msg["method"] == "thread/list"
                      else {"thread": thread or {}})
            print(json.dumps({"id": msg["id"], "result": result}), flush=True)
        elif "id" in msg:
            print(json.dumps({"id": msg["id"], "error": {"code": -32601, "message": "not in fake"}}), flush=True)


def exec_mode(argv):
    prompt = sys.stdin.read()
    ws = argv[argv.index("-C") + 1]
    out = argv[argv.index("-o") + 1]
    log = os.environ.get("FAKE_ARGV_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"argv": argv, "prompt_chars": len(prompt),
                                 "role_env": os.environ.get("RELAY_ROLE")}) + "\n")
    mode = os.environ.get("FAKE_EXPERT_MODE", "solve")
    print(json.dumps({"type": "thread.started", "thread_id": "fake-thread"}), flush=True)
    print(json.dumps({"type": "turn.started"}), flush=True)
    if mode == "sleep":
        time.sleep(60)
    edit = os.environ.get("FAKE_EXPERT_EDIT")
    if edit and mode == "solve":
        rel, text = edit.split("::", 1)
        with open(os.path.join(ws, rel), "w", encoding="utf-8") as fh:
            fh.write(text)
        print(json.dumps({"type": "item.completed", "item": {"type": "file_change"}}), flush=True)
    print(json.dumps({"type": "item.completed", "item": {"type": "command_execution"}}), flush=True)
    if mode == "garbage":
        final = "I could not produce JSON"
    else:
        final = json.dumps({
            "status": "blocked" if mode == "blocked" else "solved",
            "summary": "fake expert fixed it", "root_cause": "off-by-one",
            "decisions": ["use half-open intervals"],
            "files_changed": [{"path": edit.split('::')[0] if edit else "", "change": "fix"}],
            "verification": [{"command": "python -m unittest", "passed": True, "output_excerpt": "OK"}],
            "handback": {"next_steps": ["run tests"], "verify_commands": ["python -m unittest"],
                         "replan_if": ["tests fail again"]},
            "open_questions": ["need creds"] if mode == "blocked" else []})
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(final)
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": final}}), flush=True)
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 400,
                                                          "output_tokens": 200, "reasoning_output_tokens": 50}}),
          flush=True)


def main():
    argv = sys.argv[1:]
    if argv[:1] == ["--version"]:
        print("codex-cli 0.0.0-fake")
    elif argv[:1] == ["app-server"]:
        app_server()
    elif argv[:1] == ["exec"]:
        exec_mode(argv)
    else:
        sys.exit(2)


if __name__ == "__main__":
    main()
