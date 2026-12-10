# Changelog

All notable changes to Codex Expert Escalation (formerly Codex Orchestrator, and before that Codex Relay).
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/) (pre-1.0, so minor versions may change behaviour).

Only v0.6.0 and later are tagged GitHub releases; earlier versions exist as commits on `main`.
Numbers quoted below are from small samples in Codex Desktop (see [docs/quota-optimisation.md](docs/quota-optimisation.md)) and are not a quota-saving percentage.

## [Unreleased]

## [0.6.3] - 2026-12-10

### Added
- Jest and Vitest output adapters: `jest`, `vitest run` (through npx, pnpm exec, yarn, node entry points or package.json scripts; watch mode is never wrapped). Failure blocks are kept whole and tracked by file plus the full title chain; suites that fail to load count as errors; anything that cannot be reconciled with the summary passes through unchanged. Implemented with Codex (gpt-6.2-sol / high) and checked against real Jest 30.5 and Vitest 5.1 output.
- macOS and Linux: `scripts/install.sh` / `scripts/uninstall.sh` (plugin mode, `--dry-run`, `--with-native-agent`), `codex` found on PATH (and the CLI bundled with the macOS app), POSIX process-group cleanup and shell quoting. The offline suite now runs on Ubuntu and macOS as well as Windows; real use with Codex on those systems is not verified yet.
- `examples/bench-shipping-large` and docs/quota-optimisation.md 7.7: with 161 KB of test output the wrapper cut it by 94%, but no token saving could be shown, because Codex appears to shorten long command output before the model sees it.

### Changed
- The Chinese HANDOFF and `docs/zh-CN/` are translations of the English versions again, in sync as of 2026-12-10.

## [0.6.2] - 2026-12-10

### Added
- pytest output adapter and optional command rewriting. The wrapper keeps full failure and error blocks, tracks issues by pytest node ID (subtests, including pytest 9's native `subTest` and `subtests` reporting, by node ID plus the subtest description), and folds passing lines, progress and repeated warnings. Output it cannot reconcile is passed through unchanged. Implemented with Codex (gpt-6.2-sol / high) and checked against real pytest 9.2 output.
- `scripts/bench_exec.py` and the fixture `examples/bench-shipping`: plugin on vs off on a fresh task through `codex exec --ephemeral`, with tokens, command output and the result recorded per run. First results in docs/quota-optimisation.md 7.6.
- README: a cheaper expert setup (the everyday model at a higher effort, with a per-task cap).
- `tests/test_meta.py` fails when a test class overrides a `unittest.TestCase` member; `tests/test_bench.py` covers the benchmark parser.

### Changed
- The native expert agent file in the repository now defaults to `max`, matching the built-in default (the install script already wrote the configured effort).

## [0.6.1] - 2026-12-10

### Added
- GitHub Actions workflow running the offline test suite on Windows with Python 3.11 and 3.13 on every push and pull request.
- English README, docs and HANDOFF. The Chinese originals are kept as `README.zh-CN.md`, `HANDOFF.zh-CN.md` and `docs/zh-CN/`.
- This changelog.
- Second round of Codex Desktop results (docs/quota-optimisation.md 7.4): more plugin on/off samples, the `stuck` path end to end, both optional hooks once trusted, the native backend, and a second automatic escalation.
- Desktop retest of 0.6.1 (docs/quota-optimisation.md 7.5): bug fixes stay in light mode (7 requests, 2 of 2 runs), a flakiness check uses `--repeat` with no expert, and the native expert runs the suite through the wrapper (shown 480 bytes of a 15 KB log).
- Run wrapper `--repeat N` (2–10): runs the tests N times in one call, shows the full output once, and reports which failures came back every time and which are flaky. Recorded as a note, not as failed verifications.

### Changed
- Light mode is the default for routine edits and bug fixes, even before the cause is known (MCP instructions, `orchestrator_runs` description, skill). A task is opened only for new code in a hard area, 3+ files, a fix that fails the same way twice, or the user asking for the expert. On 0.6.0 a two-file bug fix opened a task in 2 of 2 Desktop runs.
- Reruns of unchanged code no longer make an issue `stuck` or count as failed verifications in a task; they report the failure as reproducible and advise diagnosing it, explicitly not escalating. `stuck` (and the escalation advice) now needs a fix that fails the same way twice. On 0.6.0 a one-line bug was escalated after three plain reruns.
- The expert (exec and native) is told to run test suites through the wrapper, without `--step`.
- `README.md` is now the English README.
- HANDOFF reorganised: current names and repository address, and section 11 split into "done" and "not done yet".

### Fixed
- Python bytecode (`__pycache__/`, `*.pyc`) no longer counts as a code change. Where it was not gitignored, the first test run wrote it and a plain rerun of unchanged code looked like a new fix. Found by the new CI, which runs without `PYTHONDONTWRITEBYTECODE`.
- `unittest` output of "Ran 0 tests ... OK" (Python 3.11 and older; 3.12+ prints `NO TESTS RAN`) is reported as `no_tests`, not `passed`.
- An expert run that finished in under 0.05 s (rounded to 0.0 s) was left out of the expert run count.
- Tests: a helper in `tests/test_orchestrator.py` named `fail` shadowed `unittest.TestCase.fail`, so failed assertions in that file were silently swallowed. Renamed; the two tests it hid were corrected (balanced mode was never written to the test config; the expected expert effort was still `high`, the default before 0.4.0).

## [0.6.0] - 2026-12-10

### Changed
- Public name **Codex Expert Escalation** (was Codex Orchestrator): plugin display name and descriptions, README intro, control panel, shortcuts and config header say plainly what it does. Internal ids are unchanged (`orchestrator@codex-orchestrator`, `$orchestrator`, `orchestrator_*` tools, `relay/` package, `.relay/` folder), so existing installs keep working.
- GitHub repository renamed from `codex-relay` to `codex-expert-escalation` (the old address redirects); plugin manifest and README point at the new address.

### Fixed
- Light mode no longer bypasses eager escalation. The list of work that is never "small" (parsing, text/Unicode, dates/time zones, floating point, concurrency, security, performance, data formats/public APIs, unsettled design choices) is now in the always-visible MCP instructions and the `orchestrator_runs` tool description, not only in `escalation.md`, which light mode never reads.

### Added (unversioned commit after 0.5.4, released in 0.6.0)
- Playwright Test adapter (`relay/playwright_adapter.py`) for `playwright test` or an npm/pnpm/yarn script that runs it: failure blocks and summary kept whole, passing/progress lines reduced to counts, repeated worker warnings folded.
- Optional `PreToolUse` rewrite hook (`hooks_tool.py add rewrite`): test commands the thread types itself run through the wrapper; setup statements before them are kept as they are, compound forms are left alone.
- The optional usage hook logs every request in projects with a `.relay` folder (light mode included) and rotates at 5 MB; `orchestrator_observe` counts requests by status instead of reporting failed/retried ones as unknown.
- `hooks_tool.py` manages the usage and rewrite hooks separately (`add|remove usage|rewrite|all`).
- Control panel: switches for light mode, eager escalation and tool auto-approve, and the last task's usage summary.
- Raw run logs are pruned (newest 50 or 14 days kept, never the active task's; `[workflow] run_log_keep_runs` / `run_log_keep_days`).
- The audit reports the size of Codex's own memory files and how much recent threads read them.

### Fixed (same commit)
- The run wrapper's "not confirmed" advice names only issues that failed in the previous run of the same command, once each.
- CRLF in raw output no longer becomes CR CR LF on Windows stdout (doubled blank lines in failure blocks).
- `codex_cli` closes the app-server process when the handshake fails.
- npm/npx are resolved to their `.cmd` files on Windows.

## [0.5.4] - 2026-12-09

### Added
- Light mode (`[workflow] light_small_tasks`, on by default): small changes (1–2 files, nothing hard) skip the task ledger and only run tests through the wrapper, whose command is in the `orchestrator_runs` tool description. The thread switches to `orchestrator_start` when a hard part appears, a failure repeats or the change grows. Measured: 7 model requests (same as plugin off), test output 1.9 KB vs 17.6 KB.
- `scripts/compare_threads.py` for like-for-like comparisons of Desktop threads.

### Changed (0.5.3, folded into this release)
- Plugin overhead cut after a plugin-on vs plugin-off comparison showed it outweighed the test-output saving: skill from 11.9 KB to 3.8 KB (escalation details moved to `skill/orchestrator/escalation.md`, read only before escalating); `orchestrator_start` no longer echoes goal and plan; `orchestrator_finish` returns short usage lines (full detail stays in `REPORT.md`); no per-step `step_done` records; MCP instructions no longer ask for `orchestrator_status` first.

### Fixed
- The unittest adapter parses failure headers followed by a docstring line (they were passed through raw).

## [0.5.2] - 2026-12-09

### Added
- `--reproduce` for the run wrapper: a run that only reproduces a known failure is recorded as a note, not a failed verification (it had triggered the eager escalation advice). Issues are still tracked.

### Fixed
- Observation carries the model, effort and speed tier in force when the task window opens (they were logged just before it and showed as empty), and notes that the turn finishing a task is not counted yet.

## [0.5.1] - 2026-12-08

### Added
- `orchestrator_audit` (`python -m relay.audit`): read-only check of what Codex sends every turn — speed tier, AGENTS files and size limits, measured injection, skill description totals, duplicates, possibly conflicting rules, stale paths and tool names, and this plugin's own size and hash.
- `orchestrator_index`: heading → line-range map of the project's Markdown docs, re-checked by SHA-1 on every lookup.
- `scripts/routing_cost.py`: cache hit after a mid-thread model/effort switch (median 10.4%) vs no switch (99.5%), and per-escalation costs.
- Skill: read docs by section; keep model and effort fixed within a thread.

## [0.5.0] - 2026-12-08

First version of the quota-optimisation layer. Models, efforts and acceptance criteria are left exactly as the user chose them.

### Added
- Observation (`orchestrator_observe`, and a section in the `orchestrator_finish` report): read-only summary of the thread's local Codex session log, with bytes, estimated tokens, actual tokens and account quota percentage kept separate; repeated commands and reads, `wait` polls, sub-sessions, expert runs, and what the executor spent while each expert ran.
- Run wrapper (`orchestrator_run.py`) with a Python `unittest` adapter: the command runs in full, the raw log is kept per run under `.relay/runs/`, every failure and error block is shown whole and other output verbatim; only passing-test lines and progress dots are dropped. Unknown or unparsable output passes through unchanged.
- `orchestrator_runs` (list/search/expand raw logs) and `orchestrator_issue`.
- Issue records with stable ids that tell apart reruns without a code change, the same failure after a change, a new strategy and new evidence; `stuck` after a threshold; success is never marked automatically.
- `orchestrator_finish`: stale-verification check and open issues.
- `scripts/replay_check.py`.

### Changed
- Skill and tool text ask the thread to wait with long intervals during an escalation (measured: 61 polling requests during one 14-minute expert run).

## [0.4.0] - 2026-12-08

### Added
- No downgrade escalation: the thread's real model and effort are read from the tool call's `x-codex-turn-metadata` (fallback: read-only `thread/read`), and an escalation is skipped with `skipped_not_stronger` when the expert is not stronger. `roles.model_order` ranks models.
- `expert.escalation_mode`, default `eager`: hand only the hard core to the expert before trying it, escalate on the first real failed check; `balanced` keeps the old try-first behaviour.
- On by default: while the plugin is on, tasks that change code use orchestrator mode without typing `$orchestrator`.
- Optional auto-approve for the plugin's own MCP tools (`python -m relay.settings auto-approve on`).

### Changed
- Default expert: gpt-6.2-astra / max.

## [0.3.0] - 2026-12-07

### Changed
- Renamed from Codex Relay to Codex Orchestrator: plugin `orchestrator@codex-orchestrator`, skill `$orchestrator`, MCP server `orchestrator` with `orchestrator_*` tools, agent `orchestrator_expert`, entry files, icon, panel and shortcuts; settings at `~/.codex/orchestrator/orchestrator.toml`. The `relay/` package, `.relay/` records and `RELAY_*` environment variables are unchanged.
- `install.ps1` migrates a 0.2.0 install (old plugin, marketplace, direct registration, shortcuts, agent and settings); old setting values are translated when read.

## [0.2.0] - 2026-12-07

### Added
- Packaged as a Codex plugin: the repository root is the plugin and a one-plugin marketplace (`codex-relay`), giving an on/off switch under Settings → Plugins that takes effect immediately.
- `install.ps1` installs through `codex app-server` (`marketplace/add`, `plugin/install`) and migrates the older direct registration (`-Direct` keeps it); `uninstall.ps1` uses `plugin/uninstall` and `marketplace/remove`.
- Control panel: on/off switch, expert model choice, and a helper that reopens Codex after you quit it.

### Changed
- Settings moved to `~/.codex/relay/relay.toml` so plugin updates keep them.
- The expert's `codex exec` disables the plugin with `-c plugins.relay@codex-relay.enabled=false`.

## [0.1.0] - 2026-12-07

### Added
- Relay MCP server (stdio, standard library only): `relay_start`, `relay_record`, `relay_escalate`, `relay_handback`, `relay_status`, `relay_finish`.
- Two configurable roles (executor, expert); escalation on the 2nd failed verification of a step; budgets, record and time limits with `stop_and_report`.
- Structured 8-section handoff file plus the current diff; expert run through `codex exec` with model and effort fixed by arguments, structured output schema, and no recursion; optional native sub-agent backend.
- State saved atomically under `.relay/` and resumable; append-only ledger; final report with expert tokens and subscription limit percentages.
- `$relay` skill, `relay_expert` agent, install/uninstall scripts, demo task, offline tests with a stand-in codex.
- MIT licence and non-affiliation notice. Passed minimal acceptance in Codex Desktop (one manually triggered escalation; see [docs/acceptance-baseline.md](docs/acceptance-baseline.md)).

[Unreleased]: https://github.com/Adrian-0925/codex-expert-escalation/compare/v0.6.3...HEAD
[0.6.3]: https://github.com/Adrian-0925/codex-expert-escalation/compare/v0.6.2...v0.6.3
[0.6.2]: https://github.com/Adrian-0925/codex-expert-escalation/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/Adrian-0925/codex-expert-escalation/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Adrian-0925/codex-expert-escalation/releases/tag/v0.6.0
