# Codex Expert Escalation

**English** | [简体中文](README.zh-CN.md)

[![tests](https://github.com/Adrian-0925/codex-expert-escalation/actions/workflows/tests.yml/badge.svg)](https://github.com/Adrian-0925/codex-expert-escalation/actions/workflows/tests.yml)

**A Codex plugin: your everyday model does the work, the hard parts go to a stronger model automatically, and test output is trimmed so you spend less quota.**

- **Hard parts go to an expert**: the task stays with the everyday model you picked (for example GPT-6.2 Sol). Only the genuinely hard piece (a bug that keeps coming back, a design decision, a tricky function) goes to a stronger expert model (for example GPT-6.2 Astra / max). The expert hands its result back and the original thread carries on, without redoing what is already done.
- **Saves quota**: tests run through a wrapper command. Every failure is kept in full; passing tests are reduced to a count. The same failure showing up again and again gets flagged, as a prompt to change approach or call the expert. Small changes use a light mode with no extra plugin calls.
- **Works once installed**: one switch in Codex under Settings → Plugins. While it is on, it applies automatically; nothing to invoke by hand each time.

> Formerly Codex Orchestrator (and before that Codex Relay). The plugin id `orchestrator@codex-orchestrator`, `$orchestrator` and the `orchestrator_*` tool names are unchanged, so existing installs and settings keep working.

The design draws on the plan/execute handoff that Google Antigravity Orchestrator describes publicly (see [docs/research-antigravity.md](docs/research-antigravity.md)). It is an independent implementation built on the extension points Codex Desktop already has (skill + local MCP server + custom agent), and is not affiliated with OpenAI or Google.

> Status: the core flow (on by default, calling the expert, handing back and continuing, the wrapper command, light mode) has been tested with real models in Codex Desktop; see [docs/validation.md](docs/validation.md) and [docs/quota-optimisation.md](docs/quota-optimisation.md).
> There is **no reliable percentage for how much quota it saves**: the comparison samples are few, and quota is only shown as whole percentages.

Release history is in [CHANGELOG.md](CHANGELOG.md).

## How it works

```
Codex Desktop thread (executor model, e.g. gpt-6.2-sol)
  │  $orchestrator activates the skill → orchestrator_start records goal / acceptance criteria / constraints / plan
  │  writes the code and runs the tests itself; orchestrator_record logs each verification
  │  2nd failed verification of a step / a plan assumption breaks / a design call is needed / a known hard part
  ▼
orchestrator_escalate ── builds a structured handoff file (8 sections + current diff + command log)
  │               checks budget, prevents recursion, enforces a single writer
  ▼
Expert (e.g. gpt-6.2-astra/max, a separate `codex exec` process, same workspace)
  │  solves only this one sub-problem: patches the code directly or gives a decision/diagnosis, and runs verification
  ▼
Structured result (status, changes, verification, handback.next_steps / verify_commands / replan_if)
  │
  ▼
The executor continues from the handback without redoing the expert's work → orchestrator_finish writes the report and usage
```

- **Single writer**: with the exec backend, the main thread waits until the tool call returns, so the expert is the only one writing.
- **Bounded**: escalations per task, failures per step, records, and expert time all have limits. When a limit is hit it stops and reports to you instead of looping.
- **Resumable**: state lives in the project's `.relay/` folder and every change is written atomically. After an interruption, `orchestrator_status` / `orchestrator_start` picks up where it left off.
- **Uses your subscription**: the expert runs through your local `codex exec` with your existing ChatGPT sign-in. No API key, and no other vendors are called.

## Requirements

- Codex Desktop or CLI. Windows Desktop config loading was checked on 26.1201.5006.0 / bundled codex 0.174.0-alpha.17.
- Signed in to Codex with a ChatGPT account.
- Python 3.11+ (standard library only) and Git. The Windows installer uses `python` on PATH. The macOS and Linux installer uses `python3`.

## Install (Codex plugin)

Orchestrator installs as a **Codex plugin**: the repository root is itself the plugin (`.codex-plugin/plugin.json`), and also a plugin source containing just this one plugin (`.agents/plugins/marketplace.json`, named `codex-orchestrator`). The plugin brings the orchestrator MCP server and the `$orchestrator` skill. Once installed, Codex shows a **Codex Expert Escalation** switch under Settings → Plugins.

### Windows

```powershell
powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\install.ps1
```

The script:

1. Backs up `%USERPROFILE%\.codex\config.toml` as `config.toml.relay-backup-<timestamp>`.
2. Removes any old direct registration (a `[mcp_servers.relay]` table or `%USERPROFILE%\.codex\skills\relay`), backing it up first, so nothing loads twice.
3. Adds this folder as a plugin source and installs the `orchestrator` plugin through Codex's own local interface (`marketplace/add` and `plugin/install` on `codex app-server`). The config gains just two entries: `[marketplaces.codex-orchestrator]` and `[plugins."orchestrator@codex-orchestrator"]`. Codex copies this folder to `%USERPROFILE%\.codex\plugins\cache\codex-orchestrator\orchestrator\<version>`; **after updating this folder, run the script again** so the copy is refreshed.
4. Creates the settings file `%USERPROFILE%\.codex\orchestrator\orchestrator.toml` if it does not exist. If a pre-rename `relay.toml` exists (in `%USERPROFILE%\.codex\relay\` or this folder's `config\`), it is reused; otherwise the example is copied. Settings live outside the plugin folder, so plugin updates do not lose them.
5. With `-WithNativeAgent`, copies `agents\orchestrator_expert.toml` to `%USERPROFILE%\.codex\agents\` (used by the native backend and as the skill's fallback).
6. Creates **Codex Expert Escalation** shortcuts in the Start menu and on the desktop (the control panel, see below) and removes shortcuts with the old names; `-NoShortcut` skips this.

Check the model names in the settings file first (the names `codex debug models` or the Desktop model picker shows), then **fully quit and reopen Codex Desktop** (File → Quit).

You can also install by hand inside Codex without the script: under Settings → Plugins → Add, add the plugin source (this folder, or `https://github.com/Adrian-0925/codex-expert-escalation.git`; the old `codex-relay` address redirects), then install Codex Expert Escalation. This creates no settings file or shortcuts, and the expert model uses the built-in defaults. Installing from the GitHub address has been tested (2026-12-07, in a temporary Codex config folder): after adding the git address through Codex's `marketplace/add` and `plugin/install` interfaces, the plugin source was named `codex-orchestrator`, `orchestrator@codex-orchestrator` 0.3.0 was installed, and the plugin server loaded 6 tools. The Add button in Desktop settings itself has not been clicked through step by step.

The old direct registration (bypassing the plugin system: it only appends `[mcp_servers.orchestrator]` and copies the skill) is still available with `-Direct`.

**Upgrading from the old name:** 0.2.0 and earlier were called Codex Relay (plugin `relay@codex-relay`, `$relay`, `relay_*` tools). Just run `install.ps1` again: it uninstalls the old plugin and plugin source, removes the old direct registration and the "Codex Relay" shortcuts, replaces the old `relay_expert` agent with `orchestrator_expert` (the old file is kept, renamed `.bak-<timestamp>`), and copies the old settings to the new location. The code package (`relay/`) and the per-project record folder (`.relay/`) keep their names, so old task records can still be resumed.

### macOS / Linux

Platform testing is limited to the offline GitHub Actions suite. Installation and use with real Codex on macOS and Linux have yet to be verified.

Put `python3` (3.11+) and `codex` on PATH and start Codex once to create its config. On macOS, the installer also checks the bundled CLI if `codex` is missing from PATH. [OpenAI's macOS CLI path](https://learn.chatgpt.com/docs/reference/troubleshooting)

- Install from the repository root with `bash scripts/install.sh`.
- Uninstall from the repository root with `bash scripts/uninstall.sh`.

Add `--dry-run` to preview either operation or `--with-native-agent` to install the optional native expert agent. The scripts back up `config.toml` before changing it and use `CODEX_HOME` when set (default `~/.codex`). The local plugin source records the absolute Python path for MCP startup. Rerun the installer after an update or if that Python path changes, then restart Codex. The Windows control panel and shortcuts are available through the Windows installer.

## Starting from Codex Desktop

**While the plugin is on, orchestrator mode is on (since 0.4.0).** No need to type `$orchestrator`:

1. Open your project in Desktop and pick the executor model in the model picker (the default config assumes `gpt-6.2-sol`, effort medium).
2. Just write the task, for example: `Fix the parser crash on empty input. Acceptance: python -m pytest tests/test_parser.py passes.`
   Whenever a task changes code or files, the thread works the orchestrator way and says it is using orchestrator mode. Pure questions, explanations and read-only reviews do not turn it on.
3. The thread first calls `orchestrator_start` (resuming any task in progress), then works on its own. When it needs the expert it calls `orchestrator_escalate` (this waits for the expert to finish; don't edit files in that workspace by hand meanwhile).
4. At the end the thread calls `orchestrator_finish` and reports which parts the expert handled, the verification results and the usage.

- To skip it in one conversation, just say "don't use orchestrator this time". To turn it off everywhere, switch the plugin off (see the next section).
- Typing `$orchestrator` still works, to invoke it by hand when the model did not turn it on.
- After an interruption, say "continue" in the same project and it carries on from the records in `.relay/`.

How this works: the skill allows implicit invocation (`allow_implicit_invocation: true`) and its description says it is the default for tasks that change code or files; the MCP server's instructions open with "on by default". Codex only shows the model the first ~250 characters of a server's instructions, so that rule comes first (confirmed by rendering offline with `codex debug prompt-input`: the model sees both). **Whether the model turns it on every time is the model's own call and has not been verified on real tasks.**

## Switching it on and off

**Recommended: Codex's own plugin switch.** On = orchestrator mode applies automatically; off = Codex behaves as before. The **Codex Expert Escalation** switch under Settings → Integrations → Plugins **takes effect immediately**, no restart. Tested on Desktop 26.1201.5006.0: after switching it off, a notice in the top right says the plugin is disabled ("... plugin disabled") and typing `$` in a new conversation no longer offers it; switching it on shows "enabled" and `$orchestrator` is back in the completions at once. It writes `[plugins."orchestrator@codex-orchestrator"] enabled` in `config.toml`.

**Skipping approval prompts (optional).** New Work conversations in Desktop have no approval-mode picker (Ask for approval / Approve for me / Full access) next to the input box, so every orchestrator tool call pops up "Allow once", and the most that dialog offers is "allow for this conversation". To stop the prompts in all conversations, run:

```powershell
python -m relay.settings auto-approve on
```

It only changes this plugin's own MCP server: `[plugins."orchestrator@codex-orchestrator".mcp_servers.orchestrator] default_tools_approval_mode = "approve"` (`off` sets it back to Codex's default, `auto`). Approvals for commands, file changes and other plugins are not affected. Takes effect after restarting Desktop. Note: once it is on, `orchestrator_escalate` starting the expert (which uses subscription quota) no longer asks either; it is skipped anyway when the expert is not stronger than the current thread.

## Expert model and restarting (control panel)

Double-click **Codex Expert Escalation** on the desktop or in the Start menu to open a small window; no commands to type:

- **Turn Orchestrator on / off**: one button, changing the same setting as the plugin switch. Afterwards it asks whether to restart Codex now.
  - When off, Codex no longer loads the orchestrator server and `$orchestrator` disappears from the completions. Turning it on restores both.
  - When it takes effect: the panel runs outside Codex, and a running Codex Desktop does not pick up what it writes, so Codex must be restarted (tested in both directions). For an immediate change, use the plugin switch above.
- **Restart Codex**: after clicking, choose File → Quit in Codex. Closing the window does not quit it; Codex stays in the tray. The panel waits for Codex to exit, then reopens it (for up to 3 minutes). The panel never kills Codex, so it cannot interrupt data Codex is writing.
- **Expert model**: the drop-down lists the models your account can use right now, read from Codex's own model catalogue without calling a model. Pick the effort level and click Save; orchestrator tasks started after that use the new expert, no restart needed.

The executor model is not set in the panel. It is whichever model is selected in the model picker at the bottom right of the Codex conversation; change it there and Desktop remembers. Testing showed that Desktop keeps its own record of which model new conversations use, rather than the `model` in `config.toml`, so the panel leaves it alone.

Notes:

- When the panel changes the Codex config it uses Codex's own local interface (`config/batchWrite` on `codex app-server`; the old direct registration also uses `skills/config/write`), the same writer Desktop uses for its own settings. It only touches orchestrator's own entry.
- The expert model is stored in `%USERPROFILE%\.codex\orchestrator\orchestrator.toml`, outside the plugin folder and out of Git. If the native expert agent is installed, its model is updated too.
- A project with its own `.relay\relay.toml` overrides the panel's expert settings for that project.
- An "Orchestrator" entry cannot be added to Codex's model picker: the list comes from the current model provider's catalogue (locally only the built-in, non-editable `openai`). A custom provider can only be "gateway URL + API key" or AWS Bedrock, which would mean forwarding sign-in credentials or using an API key, both against this project's boundaries, so it is not done.

## Configuration (`%USERPROFILE%\.codex\orchestrator\orchestrator.toml`, or `.relay\relay.toml` in the project, or the `RELAY_CONFIG` environment variable)

Lookup order: `RELAY_CONFIG` → the project's `.relay\relay.toml` → `%USERPROFILE%\.codex\orchestrator\orchestrator.toml` → the pre-rename `%USERPROFILE%\.codex\relay\relay.toml` → the even older `config\relay.toml` (old files are still read; the install script or the panel's first save copies them to the new location). Old values `mcp_server_name = "relay"` and `native_agent_type = "relay_expert"` are translated to the new names when read.

| Section | Key | Default | Meaning |
|---|---|---|---|
| roles | executor_model / executor_reasoning_effort | gpt-6.2-sol / medium | The executor is the Desktop thread itself; used here only for information and reports, not enforced |
| roles | expert_model / expert_reasoning_effort | gpt-6.2-astra / max | The expert model, fixed via command-line arguments |
| roles | model_order | ["gpt-6.2-sol", "gpt-6.2-astra"] | Weakest to strongest; decides which is stronger when the thread and expert use different models |
| expert | require_stronger_than_thread | true | Skip escalation when the expert is not stronger than the current thread (see below) |
| expert | escalation_mode | eager | When to call the expert: `eager` early, `balanced` try first (see below) |
| budget | max_escalations_per_task | 2 | Returns stop_and_report once used up |
| budget | max_failed_verifications_per_step | 2 | In balanced mode the 2nd failure suggests escalating (matching Antigravity's published "fail twice"); eager suggests it on the 1st |
| budget | max_records_per_task / expert_timeout_sec | 200 / 1200 | Runaway protection |
| expert | backend | exec | `exec` or `native` (a Desktop sub-agent) |
| expert | codex_command | auto | Finds the newest codex.exe bundled with Desktop, then PATH |
| usage | read_rate_limits | true | Reads the subscription usage percentage at start, before/after escalation and at finish (no model call) |

If both roles are set to the same model and effort, escalation returns `single_model` straight away: a single-model run.

**When to call the expert (`escalation_mode`).** The default is `eager`: call the expert early. Testing showed that with only "escalate when you would otherwise be guessing", a capable executor model did the hard part itself (for example computing Unicode terminal column widths with the standard library only) and never escalated. So in eager mode:

- `orchestrator_start` reminds the thread: before writing code, check each step for a hard part, and if there is one (or you are unsure), hand that piece to the expert first rather than trying it yourself. Hard parts include detailed algorithms and edge cases (text and Unicode, dates and time zones, floating point, parsing), concurrency, security and auth, data formats or public interfaces others depend on, performance, unfamiliar libraries or protocols, and design choices the user has not settled.
- On the 1st failed verification, `orchestrator_record` already suggests escalating; only obvious small mistakes (typos, missing imports, paths) are left for the thread to fix.
- Only the hard core goes to the expert, never the whole feature. The thread first splits the hard part into its own step, asks the expert for just the smallest piece (for example one helper function with a given signature, or one design decision), and says in `notes` that it will write the rest. Ordinary loops, wiring, parameters, I/O, formatting, error messages, tests and verification stay with the thread. The handoff also asks the expert to do only the core and to keep verification proportionate (a few targeted cases, not exhaustive). Why: in testing, the first version handed the whole `wrap_text` to the expert, which then checked over twenty thousand inputs and used about 31% of the 5-hour quota in one go.
- Routine edits, wiring, writing tests and running verification are still done by the thread; each task escalates at most `max_escalations_per_task` times.

Switching to `balanced` restores "try first, escalate after two failures". In either mode the no-downgrade rule wins: a thread that is not weaker than the expert does not escalate. Eager uses more expert quota.

**No "escalating downwards".** At task start and before every escalation, the server reads the model and reasoning effort the current thread is actually using and compares them with the expert's. Sources: `model` / `reasoning_effort` in the `_meta["x-codex-turn-metadata"]` Codex attaches to every tool call (tested on Codex Desktop 26.1201, present on Work threads too); failing that, a read-only `thread/read` on `codex app-server` looks the local thread up by id (Desktop Work threads are not in the local thread store, so this finds nothing for them). Comparison rules:

- Same model: escalate only if the expert's effort is higher (for example, a thread on gpt-6.2-astra / max with the expert on gpt-6.2-astra / xhigh or max does not escalate).
- Different models: ranked by `model_order`; escalate only if the expert ranks higher.
- Cannot be read or compared (`unknown`): escalation is allowed as usual, and the reason is given in the reply.

When it does not escalate it returns `skipped_not_stronger`, starts no expert and uses no budget; `expert_check` in the `orchestrator_start` reply says so up front.

**A cheaper expert.** The expert does not have to be the flagship model. If your tasks are mostly easy and the flagship is too expensive for the occasional hard part, use the same everyday model at a higher effort as the expert, and cap how much one task can spend:

```toml
[roles]
expert_model = "gpt-6.2-sol"          # same model as the thread...
expert_reasoning_effort = "xhigh"     # ...but thinking harder (the thread runs at medium)

[budget]
max_escalations_per_task = 1          # at most one expert run per task
expert_timeout_sec = 600              # stop the expert after 10 minutes
```

The same can be picked in the control panel (model and effort, then Save). Because of the no-downgrade rule, the expert only runs when it is stronger than the thread: with the expert on sol / xhigh, a thread on sol / medium or high escalates, and a thread on sol / xhigh or max does not.

## Records and usage

Each task lives in the project's `.relay/tasks/<task_id>/`: `state.json` (full state), `handoffs/E*-handoff.md` (handoff files), `experts/E*-events.jsonl` (the expert's event stream) and `REPORT.md` (the final report); `.relay/ledger.jsonl` is an append-only audit log. `.relay/` carries its own `.gitignore`, so none of it ends up in your project's commits.

What usage means, and its limits:

- Expert tokens (input / cached / output / reasoning) come from the `codex exec --json` event stream: measured values.
- Executor (Desktop thread) tokens are read, read-only, from that thread's own local session log (`~/.codex/sessions/.../rollout-*-<thread id>.jsonl`), counting only the task's time window; cloud threads have no local log and show unknown. Failed or retried model requests are not in the log; they are only captured by the optional usage hook, which you must trust (`python scripts\hooks_tool.py add`). Once installed, every project with a `.relay` folder (including light mode and threads with no task open) logs one line of status and usage per request; observation lists request counts by status per thread and time window, and the log rotates past 5 MB.
- The subscription limit is only a percentage, covers all of the account's use in that window, and is coarse; token counts are not the same as subscription quota; this project does not compute a savings percentage.

## Quota optimisation (0.5.0, first version)

No change of model, no lower reasoning effort, no weaker acceptance criteria: it only cuts irrelevant output, repeated reads and pointless retries. Detailed design, Desktop measurements and what is verified versus still a candidate are in [docs/quota-optimisation.md](docs/quota-optimisation.md).

- **Observation**: `orchestrator_observe`, and the "Observation" section of the `orchestrator_finish` report. Parses the thread's session log read-only, listing bytes, estimated tokens, actual tokens and account quota percentage separately, with unknown for anything it cannot get. It lists the executor thread's own requests and polling during escalation separately.
- **Wrapper command for tests**: `orchestrator_start` returns `run_wrapper`, for example `python -X utf8 <plugin folder>\orchestrator_run.py --step <step> -- python -m unittest -v`. The command runs in full and the raw log is saved to `.relay/runs/<run_id>/`. Every failure and error is shown in full and other output is shown as-is; only passing-test lines and progress dots are dropped. Unrecognised formats, parse failures, or a log that cannot be saved pass through unchanged. Use `orchestrator_runs` to search or expand raw logs.
- **Failure records**: the same failing test always keeps the same number. It distinguishes "rerun with no code change", "code changed but same failure", "changed strategy" and "new evidence"; a fix that fails the same way twice marks the issue stuck and suggests diagnosing, changing strategy or escalating. Rerunning unchanged code only confirms the failure is reproducible: the advice is then to diagnose it, never to escalate, and such a rerun is not counted as a failed verification. `--repeat N` runs the tests N times in one call and says which failures are consistent and which are flaky. It never marks anything as succeeded on its own. Review findings go through `orchestrator_issue`; a duplicate report returns the original number.
- **Config and context audit**: `orchestrator_audit` (or `python -m relay.audit <project folder>`). Read-only checks: speed tier, instruction file sizes and whether they exceed limits, what is actually injected, total skill description size, duplicates, possibly conflicting rules, stale references, and whether what this plugin injects has changed.
- **Project doc index**: `orchestrator_index`. Builds a "heading → line number" index of the project's Markdown docs, invalidated and rebuilt by file hash, so the thread reads only the lines it needs.
- **Switching cost**: `scripts/routing_cost.py` analyses session logs. Measured: after switching model or reasoning effort mid-thread, the median cache hit rate on the next request was only about 10% (about 99.5% without a switch). So the thread fixes its model and effort at the start, hard parts go to the expert, and the main thread does not switch.
- **Light mode** (on by default): routine edits and bug fixes, even before the cause is known, open no task ledger and only use the wrapper command for tests, saving the start and finish calls. It moves to the full flow when the new code is in a hard area (parsing, text/Unicode, dates/time zones and the like), the change grows to three or more files, a fix fails the same way twice, or the user asks for the expert. Set `[workflow] light_small_tasks = false` in `orchestrator.toml` to turn it off.
- Adapters: Python `unittest`, pytest (`pytest` or `python -m pytest`), Playwright Test (`playwright test`), Jest (`jest`), and Vitest (`vitest run`). JavaScript runners also work through `npm`/`pnpm`/`yarn` scripts. Other commands pass through unchanged.
- **Hook that switches test commands to the wrapper** (optional, not installed by default): `python scripts\hooks_tool.py add rewrite`, then trust it in Codex. Test commands the thread types itself are rewritten to go through the wrapper: statements in front of the script that set environment variables, output encoding and so on are kept as they are, and only the last test command is changed (a trailing `exit $LASTEXITCODE` is fine too). Compound forms (pipes, `&&`, redirection, here-strings and so on) pass through unchanged, and so does anything when the hook errors. Note: Codex requires a rewrite to come with `permissionDecision: "allow"`, so a rewritten test command may no longer prompt for approval (the sandbox still applies). `python scripts\hooks_tool.py remove rewrite` removes it.

## Known limitations

- The executor model is set by the Desktop model picker; Codex has no interface for an MCP server or hook to change the current thread's model.
- Whether to escalate relies mainly on the skill's instructions and the failure count in `orchestrator_record`. In Desktop the thread has spotted a hard part and escalated only its core by itself twice (parsing, and dates/time zones; see section 7.4 of [docs/quota-optimisation.md](docs/quota-optimisation.md)); that is too few runs to call it reliable.
- The expert sees the handoff file plus the current diff, not the full conversation history (a full-history fork in Codex cannot switch model, and is expensive).
- While an exec-backend expert runs, Desktop shows only one tool call in progress, not the expert's individual steps (those are in `E*-events.jsonl`).
- There is no forced hand-back for review at a fixed cadence, as Antigravity has.
- The Desktop-related behaviour above still awaits verification in real runs; the checklist is in section 5 of [docs/codex-integration.md](docs/codex-integration.md).

## Upgrade compatibility

- Never modifies the Desktop install folder, caches or private databases; everything it produces is in this repository and your project's `.relay/`.
- The codex executable path is resolved afresh on every call, so a Desktop update that changes the `bin\<hash>` folder does not matter.
- The plugin copy is written by Codex itself into `plugins\cache` via `plugin/install`; this project never edits that folder directly.
- External interfaces it depends on: `codex exec` arguments (`--json`, `-m`, `-c`, `-s`, `--output-schema`, `-o`, `--ephemeral`); `account/rateLimits/read`, `config/batchWrite`, `marketplace/add|remove` and `plugin/install|uninstall` on `codex app-server`; the plugin manifest format (`.codex-plugin/plugin.json`, `.agents/plugins/marketplace.json`, `.mcp.json`); MCP stdio; the skill folder format; custom agent TOML. The expert process disables the plugin with `-c plugins.orchestrator@codex-orchestrator.enabled=false` (the key must be unquoted; Codex ignores it quoted, tested). After a Codex update, first run:

  ```powershell
  python -m unittest discover -s D:\Orchestrator\tests
  ```

  then do a minimal check following [docs/validation.md](docs/validation.md). GitHub Actions runs the offline suite on Windows (Python 3.11 and 3.13), Ubuntu and macOS (Python 3.13).

## Uninstall and restore

```powershell
powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\uninstall.ps1
```

It backs up `config.toml` first, then uninstalls the plugin through Codex's interface (`plugin/uninstall`; Codex deletes its own plugin copy) and removes the `codex-orchestrator` plugin source; this folder is left alone. Any leftover `[mcp_servers.relay]` table and skill copy from the old direct registration are removed too. Finally it deletes the orchestrator_expert agent and the two shortcuts. Settings in `%USERPROFILE%\.codex\relay\` and the `.relay/` records in your projects are kept; delete them by hand if you want.
To pause it temporarily, the plugin switch is enough; no need to uninstall.
If you installed the optional hooks: `python D:\Orchestrator\scripts\hooks_tool.py remove all`.
To get back exactly the file from before installing, copy the latest `config.toml.relay-backup-<timestamp>` back over `config.toml` (this loses any later changes to that file).

## Licence and notices

MIT, see [LICENSE](LICENSE). No third-party code at runtime, Python standard library only; sources and exclusions are listed in [docs/release-checklist.md](docs/release-checklist.md).

This is an independent personal project, not affiliated with or endorsed by OpenAI or Google. Codex, ChatGPT, Antigravity, Gemini and the model names belong to their respective owners and are used here descriptively only.

## Layout

```
relay/              MCP server and orchestration logic (standard library only; the package keeps the name relay)
  tools.py          orchestrator_start / record / escalate / handback / status / finish
  expert.py         exec backend: runs codex exec and parses its events
  handoff.py        handoff file (8 sections)
  templates/, schemas/  expert protocol and output schema
  usage_hook.py     optional PostModelRequest usage hook
  rewrite_hook.py   optional PreToolUse hook: routes test commands through the wrapper
  unittest_adapter.py, playwright_adapter.py  output adapters
orchestrator_mcp.py        MCP entry point
.codex-plugin/      plugin manifest plugin.json (name, version, skill and MCP entry, display info)
.agents/plugins/    plugin source manifest marketplace.json (codex-orchestrator, containing only the orchestrator plugin)
.mcp.json           the plugin's MCP server definition (python ./orchestrator_mcp.py)
assets/orchestrator.svg  plugin icon (drawn for this project)
skill/orchestrator/ the $orchestrator skill for Desktop
agents/             orchestrator_expert custom agent (native backend / fallback)
config/             example configuration
scripts/            install, uninstall, demo preparation, hook management
examples/demo-task/ a small task for the minimal check
tests/              offline tests (stand-in codex, no model calls)
.github/workflows/  GitHub Actions: runs the offline tests on every push
docs/               research, integration, validation, release checklist (Chinese originals in docs/zh-CN/)
HANDOFF.md          handover notes (Chinese original: HANDOFF.zh-CN.md)
CHANGELOG.md        release history
```
