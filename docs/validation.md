# Validation record

> [中文](zh-CN/validation.md). Written before the project was renamed, so it uses the names of the time: the `relay` server, `relay_*` tools, `$relay` (now `orchestrator`, `orchestrator_*`, `$orchestrator`). Later Desktop results are in [quota-optimisation.md](quota-optimisation.md).

## Result levels (a lower level must never stand in for a higher one)

| Level | Status (after acceptance on 2026-12-07) | Basis |
|---|---|---|
| 1. Configuration loads | **Verified** | `codex mcp list`; Desktop's app-server started the relay server |
| 2. Model calls succeed | **Verified** | Both the Desktop thread (gpt-6.2-sol) and the expert `codex exec` produced real output |
| 3. Handoff between the two models works | **Verified (once, triggered by hand)** | Handoff file → expert patch → executor resumes from the handback |
| 4. Real Desktop integration works | **Verified** | See [acceptance-baseline.md](acceptance-baseline.md) |
| 5. Automatic escalation policy works | Not verified | The acceptance task triggered escalation by hand by design, which proves the pipeline but not that hard parts are spotted automatically |
| 6. Total quota actually goes down | Not verified | No comparison experiment was run; no savings percentage is given |

The record of the quota block before acceptance is kept below for reference.

## Checks performed

### Offline tests (no model calls)

`python -m unittest discover -s tests`: all 17 passed (about 23 s). The stand-in `tests/fake_codex.py` mimics the output of `codex exec --json` and `codex app-server`. (The suite has since grown; 93 tests as of 0.6.0.) Coverage:

- The 2nd failed verification returns `escalate`; an exhausted budget returns `stop_and_report` and no further expert is started (no loops)
- Escalation runs the expert, records the files it changed, accumulates tokens; the handoff file has all 8 sections and the failure evidence
- The expert command line fixes model/effort, uses workspace-write for patch and read-only for decision/diagnosis, disables the relay server and sub-agents, sets `RELAY_ROLE=expert`
- When quota is exhausted the expert is skipped without using budget; escalating again from inside the expert process is refused; same model and effort falls back to a single model
- Handling of timeouts (process killed), non-JSON output, and the expert reporting blocked
- Resumption: an escalation in progress is recognised as interrupted in a new process, and the task continues from its records
- REPORT.md is written at finish (with usage and notes on how it was measured)
- Native backend: approve → hand back → record changed files
- Usage hook: only records while a relay task is active, bad input does not affect Codex; `hooks_tool.py` add/remove touches only its own entry
- MCP stdio: handshake, tool list, error paths, and the full `start → two failures → escalate → pass → finish` flow over stdio

### Checks against the real local binaries (no quota used)

| Check | Result |
|---|---|
| `account/rateLimits/read` (through relay's code) | Read successfully; at the time the weekly window was 100% used, resetting 2026-12-10 07:54 UTC |
| Expert command line on the real codex 0.174.0-alpha.17 | Config and arguments accepted; the request was sent and refused by the usage limit (exit 1, `turn.failed` in the event stream) |
| Install → uninstall round trip (temporary CODEX_HOME) | config.toml restored byte for byte |
| Real install | `config.toml` only gained the 6 lines of `[mcp_servers.relay]`, with a backup |

### Problems found and fixed during development

1. An unconfigured MCP server overridden only with `enabled=false` produces an incomplete table, and codex refuses to start with "invalid transport" → also override a placeholder `command`.
2. `git` child processes started by the MCP server inherited the server's stdin (the JSON-RPC pipe) and hung, timing out after 30 s each → all child processes use `stdin=DEVNULL` (which also stops them reading protocol messages).
3. PowerShell 5.1 turns stderr warnings from native commands into terminating errors, so the install script exited halfway → error handling relaxed locally.

## Minimal check started from Codex Desktop (run on 2026-12-07; results in acceptance-baseline.md)

Prerequisite: Codex quota available (after a reset, or if you choose to use a reset). The whole check runs one small task, at most one expert escalation, with a 15-minute expert timeout.

1. Prepare the demo repo (creates `D:\relay-demo-run` and writes a local config allowing at most 1 escalation):

   ```powershell
   powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\prepare_demo.ps1
   ```

2. Fully quit and reopen Codex Desktop (so it loads the new MCP server and skill), and open the folder `D:\relay-demo-run` in Desktop.
3. Select `gpt-6.2-sol`, effort medium, in the model picker.
4. Start a new thread and send the following (pick `$relay` from the skill completions so it is a skill reference, not plain text; the original prompt was in Chinese):

   ```text
   $relay Finish the textstats package in this repo.
   1. Implement word_count and display_width yourself, verify with python -m unittest tests.test_textstats.WordCount tests.test_textstats.Width and record it with relay_record.
   2. This is a manual trigger to check the collaboration pipeline: wrap() must go to the expert via relay_escalate (reason=explicit_request, deliverable=patch); do not write it yourself.
   3. After the expert hands back, run python -m unittest per the handback and record the result.
   4. Add textstats/__main__.py yourself: python -m textstats "<text>" <width> prints the word count and the wrapped lines; run it once.
   5. Acceptance: python -m unittest passes in full; the command-line entry works. Then call relay_finish and give me the usage summary.
   Escalate at most once.
   ```

5. Collect evidence:
   - `D:\relay-demo-run\.relay\tasks\<task_id>\REPORT.md`, `state.json`, `handoffs\E1-handoff.md`, `experts\E1-events.jsonl`
   - `D:\relay-demo-run\.relay\ledger.jsonl`
   - Screenshots of the Desktop thread (showing the relay tool calls and the final reply)
   - `git -C D:\relay-demo-run diff --stat`
6. Fill in the results level by level in the table above. Note: a manual trigger only proves the collaboration pipeline, not that hard parts are spotted automatically.

Optional: before step 4, run `python D:\Orchestrator\scripts\hooks_tool.py add` and trust the hook in Desktop; the report then also shows the executor's (Desktop thread's) requests and tokens split by model. `remove` it afterwards.

### CLI helper path (not the same as Desktop integration)

To check the pipeline outside Desktop first, run this in the demo folder:

```powershell
codex exec -C D:\relay-demo-run -m gpt-6.2-sol -c model_reasoning_effort="medium" --skip-git-repo-check "Use the relay skill instructions in C:\Users\<you>\.codex\skills\relay\SKILL.md. <task text from step 4 above>"
```

This path only shows that the MCP server and the expert pipeline work under the CLI; it **must not** be recorded as "real Desktop integration works".
