# HANDOFF — Codex Expert Escalation (started 2026-12-07, updated 2026-12-10)

> [中文](HANDOFF.zh-CN.md).
>
> Names over time: Codex Relay (≤ 0.2.0) → Codex Orchestrator (0.3.0, at the owner's request) → public name **Codex Expert Escalation** (0.6.0). The plugin `orchestrator@codex-orchestrator`, `$orchestrator`, the `orchestrator_*` tools and the `orchestrator_expert` agent keep their names; so do the code package `relay/` and the per-project record folder `.relay/`. The GitHub repository was renamed from `codex-relay` to `codex-expert-escalation` on 2026-12-10. The acceptance records in section 5 and earlier keep the names of the time.

For the next reviewer or collaborator. Bottom line first: **phase 1 passed minimal acceptance in real Codex Desktop** (one manually triggered escalation, the full chain executor → expert → resume → finish); the baseline is in [docs/acceptance-baseline.md](docs/acceptance-baseline.md). Release history is in [CHANGELOG.md](CHANGELOG.md).

## 1. Actual environment and versions

| Item | Value |
|---|---|
| How it was developed | Claude Code running on the same Windows machine as Codex Desktop (not WSL/container/remote) |
| OS | Windows 11 Home 10.0.26100 x64 |
| Codex Desktop | 26.1201.5006.0 (MSIX) |
| codex bundled with Desktop | 0.174.0-alpha.17 |
| Standalone Codex CLI (npm) | 0.171.0 (differs from the bundled version; this project calls the bundled one) |
| Sign-in | ChatGPT subscription sign-in |
| Python / Git | 3.13 / 2.54 |
| Default roles | executor = gpt-6.2-sol / medium; expert = gpt-6.2-astra / max (from the local model catalogue; changeable in config) |

## 2. Where the project is

- Repository: `D:\Orchestrator` (Git, branch `main`); public remote https://github.com/Adrian-0925/codex-expert-escalation (created 2026-12-07 as `codex-relay` with the owner's agreement, renamed 2026-12-10; the old address redirects)
- Private notes (**not in the repository**; contain static-analysis results of unclear licensing and account information): `D:\Orchestrator-private\`

## 3. Existing files that were changed

| File | Change | How to restore |
|---|---|---|
| `%USERPROFILE%\.codex\config.toml` | Now: only `[plugins."orchestrator@codex-orchestrator"]` and `[marketplaces.codex-orchestrator]` belong to this project; nothing else was touched (each step checked with a diff). History: phase 1 appended `[mcp_servers.relay]` → changed to the plugin `relay@codex-relay` → renamed to the current plugin | Backup before the rename `config.toml.orchestrator-backup-20261207-131626`; before switching to a plugin `config.toml.relay-uninstall-backup-20261207-125856`; before the first install `config.toml.relay-backup-20261207-082703`; or run `scripts\uninstall.ps1` |
| `%USERPROFILE%\.codex\plugins\cache\codex-orchestrator\` | The plugin copy Codex wrote via `plugin/install` (the old `codex-relay` copy was removed by `plugin/uninstall`) | Removed by uninstall |
| `%USERPROFILE%\.codex\orchestrator\orchestrator.toml` | New, copied from `%USERPROFILE%\.codex\relay\relay.toml` (which was itself copied from the original `config\relay.toml` in 0.2.0, and is kept) | Delete by hand |
| `%USERPROFILE%\.codex\skills\relay\` | Added in phase 1; removed when switching to the plugin (the plugin brings its own skill) | — |
| `%USERPROFILE%\.codex\agents\orchestrator_expert.toml` | New; the old `relay_expert.toml` was kept, renamed `relay_expert.toml.bak-20261207-131626` | Removed by uninstall |
| Start menu / desktop shortcuts | "Codex Orchestrator" (from 0.6.0, `install.ps1` creates them as "Codex Expert Escalation"); the old "Codex Relay" ones were removed | Removed by uninstall |

Not changed: `hooks.json` (the usage hook is offered as a tool, not installed), the 6 existing custom agents, the disabled `codex-orchestrate` skill, `AGENTS.md`, the Desktop install folder and any database.

## 4. Features completed

- `relay` MCP server (stdio, pure standard library): `relay_start / relay_record / relay_escalate / relay_handback / relay_status / relay_finish`
- Two configurable roles; escalation reasons enumerated (repeated_failure, wrong_assumption, design_decision, hard_subproblem, explicit_request)
- The 2nd failed verification suggests escalating; limits on budget, record count and expert time; `stop_and_report` once over a limit
- Structured handoff file (goal and acceptance, constraints, done so far, current code state and diff, commands and results, failed attempts, blockers, expected deliverable)
- Expert exec backend: model/effort fixed by arguments, writable for patch, read-only for decision/diagnosis, recursion and sub-agents disabled, structured output schema
- Native backend (Desktop sub-agent `relay_expert`) + `relay_handback`
- Single writer: the exec backend blocks synchronously; only one escalation in progress per workspace at a time
- State persisted and resumable after interruption; append-only audit log; final report
- Usage: expert tokens (measured); subscription limit percentages (start / before and after escalation / finish); an optional PostModelRequest hook to record executor usage
- With quota exhausted the expert is not started and no budget is used; same model and effort falls back to a single model
- Install/uninstall scripts (backup, checks, automatic restore on failure), demo task and preparation script
- Packaged as a Codex plugin (0.2.0): the repository root is both the plugin and the plugin source `codex-relay`; `install.ps1` installs as a plugin by default and migrates the old direct registration; settings moved to `~/.codex/relay/relay.toml`; the expert process disables the plugin with `-c plugins.relay@codex-relay.enabled=false`. Tested in Desktop: Codex Relay appears under Settings → Plugins, the switch takes effect immediately (`$relay` appears in or disappears from completions accordingly), and the plugin's MCP server loads 6 tools
- Renamed to Codex Orchestrator (0.3.0): `install.ps1` migrates a 0.2.0 install automatically (uninstalls the old plugin and plugin source, swaps the agent and shortcuts, copies settings); old names in old settings files are translated when read. Tested in Desktop: after a restart Plugins shows "Codex Orchestrator · codex-orchestrator" with no leftover Codex Relay; `$orch` completes to one "Orchestrator … From Orchestrator" entry; the plugin MCP server loads 6 `orchestrator_*` tools. The renamed switch's immediate effect was not retested (same mechanism, tested in 0.2.0)
- Automatic mode (0.4.0): while the plugin is on, tasks that change code go through orchestrator by default (MCP server instructions + skill description + `allow_implicit_invocation`); `codex debug prompt-input` confirms the model sees both
- No downgrade escalation (0.4.0): reads the thread's actual model and reasoning effort from the `x-codex-turn-metadata` (`model`, `reasoning_effort`) attached to tool calls, falling back to a read-only `thread/read` (Desktop Work threads are not in the local thread store and `thread/list` cannot find them; tested); when the expert is not stronger than the thread it returns `skipped_not_stronger`, starts no expert and uses no budget. Same model compares effort, different models use `roles.model_order`; unreadable means allowed as usual. Default expert changed to gpt-6.2-astra / max. Tested in Desktop (thread gpt-6.2-astra / max): the first version used `thread/list`, could not find the Work thread, judged it unknown and still escalated once. Retested after switching to call metadata (2026-12-08, a new thread after Chat and Work were merged, gpt-6.2-astra / max, asked in English): the ledger shows `escalation_skipped_not_stronger` and no `escalation_started`; the thread did not spawn a sub-agent in place of the expert, designed its own edge cases, and 6 tests passed. orchestrator tool calls raised no approval prompt, and "Approve for me" was present next to the input box; the reply was in Chinese (from the language rule in `~/.codex/AGENTS.md`). Same day, unprompted retest (gpt-6.2-sol / medium, an ordinary request in Chinese with no mention of orchestrator or the expert; the task was computing terminal column width with the standard library only, including combining marks, zero-width-joiner emoji, skin tones and flags): the thread called `orchestrator_start` by itself per the skill, made 5 records and called `orchestrator_finish`, with a complete ledger; it got it right first time with no failed verification, so it did not escalate (`escalations` empty, expert usage 0); 14 tests passed and 13 hard cases checked were all correct. At that point the thread had never escalated to the expert on its own in Desktop
- Eager escalation (`expert.escalation_mode`, default `eager`): the owner asked for the expert to be used as much as sensible. The `next` of `orchestrator_start` lists kinds of hard parts and asks the thread to hand them to the expert first when present or uncertain, rather than trying itself; `orchestrator_record` returns `escalate` on the 1st failed verification (except obvious small mistakes). No prompt when the thread is not weaker than the expert or the budget is used up. `balanced` restores the old behaviour. The mode is stored in the task's `state.json`, so changing config mid-task does not affect a task already started. Reinstalled into the plugin cache. Tested in Desktop (2026-12-08, gpt-6.2-sol / medium, an ordinary request in Chinese with no mention of the expert: wrap lines by display width with the standard library only, covering mixed Chinese/English, emoji sequences, combining marks, line-start prohibition rules and forced breaks): 13 s after starting, the thread escalated by itself (`hard_subproblem`, step "implement Unicode line breaking", deliverable patch); the expert astra / max ran for 871 s, input 321,968 tokens (cached 290,944), output 32,089 (reasoning 26,419), status solved, changed wordtools.py; the thread took over, added 7 tests, 21 tests passed, and 7 hard cases checked were correct. 5-hour quota 51% → 82% (almost all of it the expert). The thread's final reply did not include the usage line from `orchestrator_finish`. Problem: the thread's plan had only two steps, "implement Unicode line breaking" and "add tests and verify", handing the whole function to the expert (which also exhaustively checked 23,405 inputs) — not "hard parts to the expert, easy parts myself". Changed: the eager prompt and the skill now ask to hand over only the hard core (the smallest piece, such as one helper function or one decision), stating in `notes` what the thread will do itself; the expert instructions (`expert_protocol.md`) ask it to do only the core and keep verification proportionate. Retested on 2026-12-10 ([docs/quota-optimisation.md](docs/quota-optimisation.md) 7.3): the expert was handed only one decision question (138 s)

## 5. Verification actually performed, and results

- All 17 offline unit/flow tests passed (stand-in codex, no model calls), including the full flow over MCP stdio.
- Real codex: reading subscription limits worked; the expert command line was accepted and sent a request, which was refused with "usage limit reached".
- Offline rendering of the model-visible prompt (`codex debug prompt-input`): the relay server started and its instructions were injected; the `relay_expert` role shows as astra/high and not changeable; the skill loads (explicit invocation mode).
- An install/uninstall round trip on a temporary CODEX_HOME left config.toml byte-for-byte identical; the real install appended only the expected 6 lines.
- 3 problems found and fixed (see validation.md).

## 6. Not verified

- The expert's actual server-side model (`codex exec --json` does not report the model name; only the requested value can be recorded).
- The native backend's actual model; the actual fields of the usage hook.
- Whether the automatic escalation policy works; whether quota goes down (no comparison experiment, no percentage given). (Later partial results: section 11.)

## 7. Has it run successfully in a real Desktop flow?

**Yes (2026-12-07, commit `16e4960`).** One small task, one explicit_request escalation; the expert's patch passed all 9 tests, and the executor resumed from the handback and finished the CLI entry. At that point the automatic escalation policy and quota savings were still unverified.

## 8. Does it use the existing subscription path?

Yes. The expert uses the existing ChatGPT sign-in through the local `codex exec`; no API key, no other paid plan.

## 9. Usage data available and its limits

| Data | Source | Nature |
|---|---|---|
| Expert input / cached / output / reasoning tokens | `turn.completed` in `codex exec --json` | Measured |
| Expert time | Process timing | Measured |
| Subscription limit used percentage (each window) and reset time | `account/rateLimits/read` | Measured, but whole percentages covering all of the account's use; cannot be attributed to a single task |
| Executor tokens | Per-request records in the Desktop session log (read during acceptance; read automatically by the observation module since 0.5.0); or the optional PostModelRequest hook | Measured from the session log; hook not installed |

Tokens are not the same as subscription quota; no savings percentage has been computed.

## 10. Specific blockers

Resolved: acceptance was completed after switching to a Plus account. Note that Desktop's "Approve for me" approval mode runs an extra reviewer model (12 rounds this time), so the approval mode must be fixed when comparing cost.

## 11. Work since phase 1, and what is next

### Done

1. Phase 2, "quota optimisation that keeps model capability", first version (0.5.0, 2026-12-08): observation module, `unittest` output adapter and run wrapper, failure/review issue records, replay check script. Design, measurements, and verified-vs-candidate lists are in [docs/quota-optimisation.md](docs/quota-optimisation.md). Measured: while the expert ran, the executor thread polled `wait` every second, 61 requests and about 3.02 million input tokens in 14.5 minutes; long waits are now required in the skill and tool descriptions. Retested on 2026-12-10: the main thread waited once a minute (4 requests in 138 s).
2. Items 5 and 6 (0.5.1): `orchestrator_audit` read-only audit; `orchestrator_index` doc index (invalidated by hash); `scripts/routing_cost.py` switching-cost statistics. Measured: after switching model or effort midway, the median cache hit was 10.4% (99.5% without switching); approach B's largest extra cost is polling while waiting. Results in sections 5 and 6 of docs/quota-optimisation.md. Desktop test of 0.5.1 on 2026-12-09: the thread ran tests through the wrapper by itself, verifications were recorded automatically, and the final report had observation data (section 8 of docs/quota-optimisation.md); the failure path was tested too (issues I1, I2 created → became passing on run evidence after the fix); `--reproduce` was added as a result.
3. Item 8 like-for-like comparisons (0.5.3, 2026-12-09, section 7 of docs/quota-optimisation.md): same start, same model and effort, same request, plugin on vs off. In 0.5.2 the plugin's own overhead (reading the skill 11.9 KB, finish 6.6 KB, etc.) exceeded the test output the wrapper saved; after slimming in 0.5.3, total tool output of 30 KB was below the 47 KB with the plugin off, and uncached input and output tokens were level with plugin off, but there were still about 3 extra model requests (about 130k more total input tokens, nearly all cached). Only one pair of samples.
   Light mode (0.5.4): small changes open no task, only the wrapper is used; another run on the same baseline gave 7 requests (same as plugin off), total input 273,672 (plugin off 249,454), test output 1.9 KB (plugin off 17.6 KB), 63 s (plugin off 86 s).
   Further Desktop tests on 2026-12-10 (section 7.3 of docs/quota-optimisation.md): the repeated-failure trap did not catch the thread (it found the root cause first time, so repeat detection is still only verified locally); found that light mode bypassed eager escalation (the hard-part list was in escalation.md, read only in the full flow), so the list was put into the MCP instructions and tool descriptions visible every turn; after the fix parse_duration went through the full flow and handed one decision question to the expert, expert 138 s, main thread waiting once a minute, 19/19 correct (the light-mode run got 18/19); two pairs of everyday small tasks, on vs off, differed within noise.
4. Confirmed in Desktop during acceptance: an MCP call of about 70 s in code mode, `codex exec` under the Windows sandbox, `$relay` skill injection.
5. Licence decided as MIT, commits keep the owner's development email; the checks in section 5 of [docs/release-checklist.md](docs/release-checklist.md) are run before each release.
6. 0.5.x extras: Playwright Test adapter, optional `PreToolUse` rewrite hook and `PostModelRequest` usage hook (both need trusting in Codex), control panel switches.
7. 0.6.0 (2026-12-10): public name Codex Expert Escalation, repository renamed to `codex-expert-escalation`, release v0.6.0 published. Same day: main README and docs in English (Chinese originals in README.zh-CN.md, HANDOFF.zh-CN.md, docs/zh-CN/), GitHub Actions running the offline tests on Windows with Python 3.11 and 3.13, CHANGELOG.md.
8. 0.6.1 (2026-12-10): fixes from the second Desktop round (light mode for bug fixes, `--repeat`, no escalation on plain reruns, expert uses the wrapper), plus bugs found by the first CI runs (bytecode counted as a code change, "Ran 0 tests ... OK" on Python 3.11, sub-0.05 s expert runs not counted, a test helper that swallowed assertion failures). Released as v0.6.1.
9. 0.6.2 (2026-12-10): pytest output adapter (including pytest 9's native subtest reporting), implemented with Codex (gpt-6.2-sol / high) on a branch and checked against real pytest 9.2 output; headless benchmark `scripts/bench_exec.py` with the fixture `examples/bench-shipping` (results in [docs/quota-optimisation.md](docs/quota-optimisation.md) 7.6); a cheaper-expert example in the README; `tests/test_meta.py` guarding against test helpers that override `unittest.TestCase` members. Released as v0.6.2.
10. 0.6.3 (2026-12-10): Jest and Vitest adapters and macOS/Linux support (install.sh, codex lookup, POSIX fixes, CI on Windows, Ubuntu and macOS), each done by Codex (gpt-6.2-sol) on its own branch in parallel and reviewed before merging; Chinese docs re-synced; long-output benchmark (docs/quota-optimisation.md 7.7). Build-command adapters were dropped: their output is almost all errors, so there is nothing to fold.

### Not done yet

Tested in Desktop on 2026-12-10 (second round, [docs/quota-optimisation.md](docs/quota-optimisation.md) 7.4): more plugin on/off samples, the `stuck` path end to end, both hooks once trusted, the native backend (sub-agent ran as gpt-6.2-astra / max), and a second automatic escalation of only the hard core. Problems that round found, changed in 0.6.1 (released as v0.6.1 on 2026-12-10) and confirmed fixed in Desktop the same day (section 7.5 of the same doc):

1. On 0.6.0, light mode was not used for a two-file bug fix in 2 of 2 runs; the full flow costs about 3 extra requests. Now: instructions, tool description and skill make light mode the default for bug fixes too.
2. A "check if it is flaky" request makes the thread loop raw test runs outside the wrapper (49 KB of test output in one run). Now: `--repeat N`.
3. Eager mode escalates a `stuck` failure even when the bug is simple (+8% quota for a one-line fix). Now: reruns of unchanged code only say "reproducible, diagnose it", and `stuck` needs a fix that fails the same way twice.
4. The native expert sub-agent runs tests without the wrapper. Now: the expert protocol and the native agent name the wrapper.

Still open:

1. A savings figure: measured headless on two output sizes, 3 runs per condition each ([docs/quota-optimisation.md](docs/quota-optimisation.md) 7.6 and 7.7). The wrapper cut test output by 82% (42 KB) and 94% (161 KB), but no token saving could be shown: Codex appears to shorten long command output before the model sees it, so plugin-off runs did not pay for the full output either. Left open only in case a different kind of task (failures buried mid-output, many reruns) shows a difference.
2. The `same_failure` classification has not occurred in Desktop (verified in the offline tests only; it needs a thread whose fix fails the same way twice, which cannot be forced).
3. macOS and Linux: covered by the offline suite on CI; installing and using the plugin with real Codex on those systems is not verified.
