# Quota optimisation that keeps model capability: first version (2026-12-08)

> [中文](zh-CN/quota-optimisation.md).

Goal: cut repeated reads, irrelevant tool output, mechanical data shuffling and pointless retries. The model, reasoning effort and acceptance criteria the user chose are never changed. The existing multi-model routing (executor + expert) stays as it is and counts towards the total.

The first version does only three things: **an observation module**, **one output adapter** (Python `unittest`) and **basic failure records**. It will be extended once there are real results.

## 1. Environment check

| Item | Result | Basis |
|---|---|---|
| Desktop version | Codex Desktop (MSIX `OpenAI.Codex`) 26.1201.5006.0 | `Get-AppxPackage` |
| Bundled codex | 0.174.0-alpha.17 | bundled `codex.exe --version` |
| Execution environment | Since Chat and Work were merged, a new conversation with "This computer" selected runs locally: `environments.local` in the session log, PowerShell as the shell, writable workspace, restricted network | Local session logs (read-only) |
| Orchestration | The thread orchestrates tool calls with `exec` code cells (JavaScript) containing shell commands and MCP calls, and waits on long jobs with `wait` | Tool name counts in session logs: `exec`, `wait` |
| MCP | The plugin's MCP server loads normally; every call carries `_meta["x-codex-turn-metadata"]` (model, reasoning effort, thread id) | Desktop test (0.4.0) |
| Hooks | The `hooks` feature is stable and Desktop supports it, but hooks only run once the user trusts them in settings. `PostToolUse` cannot replace an MCP tool's output (`updatedMCPToolOutput` not yet supported); `PreToolUse` can rewrite input. `PostModelRequest` carries token usage and request status | `codex features list`; official docs learn.chatgpt.com/docs/hooks (no version stated) |
| Usage data available | The local thread's session log `~/.codex/sessions/YYYY/MM/DD/rollout-*-<thread id>.jsonl` has: tokens per request (input, cached, output, reasoning), model, reasoning effort, speed tier (`service_tier`), the account quota percentage after each request, each command's output, exit code and duration, MCP call results, turn durations, interruptions, compactions; auto-review sub-sessions (`guardian_review`) link to the thread via `parent_thread_id` | Read-only parsing of local session logs |
| Not available | Failed or retried model requests (not in the session log; only via a trusted `PostModelRequest` hook); cloud threads (no local log) | Same |

CLI results were not taken as Desktop results: every row above comes from logs Desktop itself wrote, or from tests in Desktop.

## 2. What was implemented

### 2.1 Observation module (`relay/observe.py`, tool `orchestrator_observe`, also part of `orchestrator_finish`)

- Parses the thread's own session log read-only, with no model calls. Account and user IDs are not read into reports.
- Four kinds of number are shown separately, never mixed:
  - **Bytes**: the actual size of tool output;
  - **Estimated tokens**: bytes / 4, clearly marked as an estimate;
  - **Actual tokens**: the usage Codex recorded for each request;
  - **Account quota**: the quota percentage Codex recorded. It is shared by the whole account (other threads, auto-review and the expert all count), so for this thread it is only an upper bound.
- It also counts:
  - the same command run repeatedly, the same file read repeatedly;
  - `wait` polls;
  - the cost of sub-sessions (auto-review);
  - expert runs (numbers from the ledger);
  - the executor thread's own cost during each escalation;
  - completed turns, interruptions and compactions.
- Anything it cannot get is written as unknown, never guessed.

### 2.2 Output adapter (`relay/unittest_adapter.py`, `relay/runs.py`, `orchestrator_run.py`)

- The thread runs the wrapper command in its own shell, so the command is still bound by the thread's sandbox: `python -X utf8 <plugin>/orchestrator_run.py --step <step> -- python -m unittest -v`.
- The command runs in full. stdout and stderr are saved, in their original order, to `.relay/runs/<run_id>/raw.log`, with a `meta.json`: command, folder, start and end time, exit code, code version (HEAD + hashes of changed files), bytes and lines. Every run gets a new folder; nothing is overwritten.
- The structured result contains:
  - the exit code and run status;
  - counts of passed, failed, errors, skipped, expected failures and unexpected successes;
  - **every failure block and error block in full** (with the full traceback);
  - skip reasons;
  - **all other output outside the failure blocks, as is** (test prints, warnings and their source lines, logs, anything after the summary).

  Only two kinds of content are dropped: passing-test lines and progress dots, and only when the counts in the summary line add up.
- In the following cases the output passes through unchanged, with the reason given:
  - an unrecognised command or format;
  - counts that do not add up;
  - more than one summary;
  - a parser error;
  - a timeout or interruption;
  - the program failing to start;
  - the log cannot be saved;
  - the structured result is not shorter than the original.
- Reading the original back uses `orchestrator_runs`:
  - `list`: recent runs;
  - `search`: substring or regex search, with line numbers and context;
  - `expand`: expand a range of lines.

### 2.3 Failure and review issue records (`relay/issues.py`, tool `orchestrator_issue`)

- Each issue records: an id, evidence, fixes tried (`--strategy`), the code version when it appeared, and its current status. Stored in `.relay/issues.json`, kept across tasks.
- The same failing test always has the same id. A review issue reported again returns the original id (`already_reported`) rather than counting as a new finding.
- Each occurrence is classified as one of:

  | Classification | Meaning | Counts as a "pointless repeat"? |
  |---|---|---|
  | `no_code_change` | Code unchanged, just rerun | Yes |
  | `same_failure` | Code changed, identical failure, no new strategy given | Yes |
  | `same_failure_new_strategy` | Same failure, but a new strategy | No |
  | `new_evidence` | The failure itself changed | No, and resets the streak |
  | `regressed` | Passed before, failing again | No |

  When pointless repeats reach the threshold (reusing `max_failed_verifications_per_step`, default 2), the issue is marked `stuck` and diagnosing, changing strategy or escalating is suggested.
- Nothing is marked as succeeded automatically:
  - an issue for a failing test only becomes `passing` when a later run shows that test passing (which needs `-v` to show test names); a run without `-v` only says "not confirmed";
  - marking a review issue `fixed` requires evidence;
  - an issue for a failing test cannot be marked `fixed` by hand.
- Verification is still required after code changes: `orchestrator_finish` compares the current code version with the version at the last wrapped run. If they differ it reports `stale`, as a reminder to rerun the tests.

## 3. Replay check (local, read-only)

`scripts/replay_check.py` feeds every real `-m unittest` output in the local session logs, plus the raw logs saved by the wrapper, through the adapter one by one. It checks three things:

- whether the counts add up;
- whether every FAIL/ERROR header, the last line of every traceback, and every warning appears in the structured result;
- whether the structured result is longer than the original.

| Replay corpus | Items | Parsed | Passed through | Information lost | Longer than original |
|---|---|---|---|---|---|
| Session logs (last 60 days) + wrapper logs | 15 | 15 | 0 | 0 | 0 |

The first replay round found one loss of information: the second line of a warning (the source line) and one hint line were dropped. After changing to "keep output outside failure blocks as is", information lost fell to 0.

The originals in this corpus total 31,493 bytes and the structured results 25,295 bytes. Most are small suites or mostly failures, so there is little to compress. This is only a change in **output bytes**, not tokens, and certainly not subscription quota.

## 4. Observations from Desktop (today's 3 test threads, read-only replay)

| Thread | Model / effort / speed tier | Requests | Actual input tokens (cached) | Output tokens | Tool output bytes (estimated tokens) | Account quota, 5h (account-wide) | Expert |
|---|---|---|---|---|---|---|---|
| word_lengths (no-downgrade test) | gpt-6.2-astra / max / default | 16 | 649,785 (568,576) | 8,420 | 38,326 (≈9,581) | 29% → 46% | Skipped |
| display_width (unprompted test) | gpt-6.2-sol / medium / default | 17 | 731,088 (685,952) | 5,695 | 29,003 (≈7,250) | 47% → 50% | None |
| wrap_text (eager escalation test) | gpt-6.2-sol / medium / default | 70 | 3,473,545 (3,413,504) | 8,788 | 72,103 (≈18,025) | 50% → 82% | 1, 871 s |

**Finding: polling during escalation.** In the wrap_text run, during the expert's 14.5 minutes the executor thread sent 61 model requests of its own, 41 of them `wait` polls one second apart. These requests used 3,019,744 input tokens (99.4% from cache) and 5,887 output. How cached tokens count against quota is not public, so only tokens are reported here, not converted to quota.

What was done about it:

- The skill and the `orchestrator_escalate` tool description now ask for long waits instead of polling;
- the `orchestrator_finish` report lists separately "the executor thread's own requests, polls and tokens during escalation".

**This change has not yet been retested in Desktop.**

## 5. Config and context audit (item 5)

`relay/audit.py`, tool `orchestrator_audit`, command line `python -m relay.audit <project folder>`. Entirely read-only: no model calls and no config changes.

It checks:

| Check | How |
|---|---|
| Speed tier | `service_tier` in `config.toml`, and the tier actually used by the last 30 threads (from session logs) |
| Instruction files | `AGENTS.md` / `AGENTS.override.md` globally and in every folder level of the project: size, estimated tokens, whether over `project_doc_max_bytes` (default 32 KiB; anything over is truncated) |
| What is actually injected | How large the AGENTS text Codex actually put into context was, and how many skills were listed, according to this project's latest thread's session log |
| Duplicates | Identical lines across instruction files and skill descriptions (compared after normalisation) |
| Possible conflicts | Two rules on the same topic (≥ 50% word overlap) where one is a negation. Only flagged for a person to judge; no conclusion drawn automatically |
| Stale content | Paths mentioned that no longer exist; this plugin's old renamed tool names (`relay_*`) or `orchestrator_*` names that do not exist |
| Skills | Total size of the skill descriptions listed every turn, and the largest ones. Skill bodies are only read when used, so long content is cheaper in a skill than in AGENTS.md |
| This plugin's own injection | The size of its instructions plus tool definitions, and whether that changed since the last audit (the content is fixed per version and has nothing that changes per call, so it can stay in the prompt cache) |

**Invalidation:** the result carries an `inputs_hash` covering every file read; if any of them changes, the result is out of date and must be rerun. Audit results are not cached; the only thing saved is the hash of this plugin's injected content.

Actual results on the test project:

- The configured speed tier is `default`, but of the last 30 threads, 7 used `priority` (the faster tier) and 23 used `default`.
- Global AGENTS.md is 1,057 bytes, about 264 tokens; the session log shows 1,055 bytes actually injected, consistent.
- 45 skills are listed every turn, with descriptions totalling 12,364 bytes, about 3,091 tokens; the largest is openai-docs (624 bytes).
- This plugin's instructions and tool definitions total 8,485 bytes, about 2,121 tokens.
- No duplicates, conflicts or stale references.

**A light index of project knowledge:** `relay/kindex.py`, tool `orchestrator_index`.

- It only maps the project's own Markdown docs (README, AGENTS.md, HANDOFF.md, files under docs/) as "heading → line range", stored in `.relay/index.json`.
- The thread looks up a topic first, then reads only those lines instead of the whole file.
- **Invalidation:** every entry carries the file's SHA-1, checked before every query: a changed file is re-indexed, a deleted one removed, a new one added. So it never returns stale line numbers.

## 6. Switching cost: switching models in phases of a long session vs a stable main session with a local expert (item 6)

`scripts/routing_cost.py` reads the local session logs of the last 60 days and this project's ledger, read-only, and outputs only aggregate numbers.

### 6.1 Switching model or reasoning effort within one thread (the cost of approach A)

Data from 355 threads with usage records, 18,927 pairs of consecutive requests. So as not to count "cache expired" as the cost of "switching", pairs are grouped by the gap between the two requests:

| Case | Pairs | Cache hit on the later request (median) | Uncached input tokens (median) | Context size (median) |
|---|---|---|---|---|
| Switched model or effort, gap ≤ 5 min | 17 | 10.4% | 126,614 | 151,177 |
| Switched model or effort, gap > 5 min | 6 | 11.2% | 166,907 | 216,271 |
| No switch, gap ≤ 5 min | 18,704 | 99.5% | 805 | 148,185 |
| No switch, gap 5–60 min | 146 | 85.5% | 8,588 | 83,619 |
| No switch, gap > 60 min | 54 | 10.0% | 129,119 | 171,727 |

Conclusions:

- **Switching model mid-thread, or even just switching reasoning effort, invalidates almost the whole cache.** The next request has to send the whole conversation (median about 150k tokens) again uncached; only a fixed prefix of about 15k tokens still hits.
- Nearly all of these 23 switches were manual switches in the Desktop picker between xhigh ↔ max, or sol ↔ astra.
- **Approach A** means "switch to the strong model → do the hard part → switch back": at least two switches per hard part, i.e. two uncached reads of about 150k tokens each. On top of that, every request in the strong-model stretch carries the whole long context.
- Just pausing for over an hour also expires the cache, with the same effect as a switch; pauses of 5–60 minutes mostly still hit.

### 6.2 Stable main session with a local expert (approach B, what this plugin does)

| Item | First escalation (12-07, small problem, astra / max) | Second escalation (12-08, Unicode line breaking, astra / max) |
|---|---|---|
| Handoff file | 5,287 bytes | 14,220 bytes |
| Expert time | 91 s | 871 s |
| Expert input tokens (cached) | 99,176 (74,368) | 321,968 (290,944) |
| Expert output tokens (reasoning) | 1,972 (1,237) | 32,089 (26,419) |
| Commands the expert ran (file reads) | 4 (2) | 11 (1) |
| Size of the result handed back (the `orchestrator_escalate` return) | Not measured (no observation module yet) | 4,922 bytes |
| Main thread context at escalation | — | 42,918 tokens |
| Main thread's own requests while waiting | — | 61 (41 `wait` polls) |
| Main thread input tokens while waiting (cached) | — | 3,019,744 (3,000,960) |

Conclusions:

- The expert starts from a 5–14 KB handoff file rather than reading the main thread's whole history; the main thread does not switch model, so its cache stays intact. The handoff and the hand-back themselves are only a few thousand to just over ten thousand bytes.
- **Approach B's largest extra cost is not the handoff but the main thread polling while it waits**: in one 14.5-minute escalation, the main thread sent 61 requests of its own.
  - These requests hit the cache 99.4%, but how cached tokens count against quota is not public, so they cannot be called free.
  - Without polling, the main thread would send its next request after a 14.5-minute pause; by the "5–60 minutes" row in 6.1, the cache would still hit about 85%.
  - 0.5.0 already asks for long waits in the skill and tool descriptions; the effect has not yet been retested in Desktop.
- The expert's own exploration (11 commands) and reasoning output are the second largest cost; 0.4.x already asks that only the hard core goes to the expert and that verification be kept proportionate.

### 6.3 Recommendations

- Choose the model and reasoning effort when a thread starts and do not change them in the picker midway. Hand hard parts to the expert through this plugin, and leave the main thread alone.
- Keep this plugin's injected instructions and tool definitions fixed per version (the audit checks the hash), with nothing that changes per call.
- No "clear or compact the session every N tokens" rule. The data shows long contexts are not expensive when the cache hits; what is expensive is the cache invalidation caused by switches and long pauses.
- Samples are limited: approach B has only two escalations. Approach A's numbers come from the user's manual switches, not a purpose-built comparison. The like-for-like comparison of item 8 still has to be done in Desktop.

## 7. Like-for-like comparison (item 8, step 2, 2026-12-09, preliminary)

Identical conditions:
- the same starting commit of the repo (`8e9aa5f`: `clip` has a bug, 2 of 181 tests fail, about 16 KB of verbose output);
- model gpt-6.2-sol / medium / default;
- the same request: "Some tests are failing now; find the cause, fix it, and get all the tests passing";
- the same acceptance criterion: all tests pass.

The repo was reset to that commit after each run. Numbers come from `scripts/compare_threads.py`, which reads each thread's session log read-only.

| | A: plugin on (0.5.2) | A': plugin on (0.5.3, slimmed) | B: plugin off |
|---|---|---|---|
| Completed / all tests pass | Yes | Yes | Yes |
| Regressions | None (one extra edge-case test added) | None | None |
| Model requests | 10 | 10 | 7 |
| Input tokens (cached) | 385,511 (346,368) | 380,587 (343,424) | 249,454 (213,888) |
| Uncached input tokens | 39,143 | 37,163 | 35,566 |
| Output tokens | 2,088 | 1,479 | 1,494 |
| Turn time | 108 s | 209 s | 86 s |
| Total tool output | 50,173 bytes | 30,441 bytes | 46,705 bytes |
| Of which test output (runs) | 2,122 bytes (2) | 3,519 bytes (3) | 17,575 bytes (3) |
| Of which this plugin's tool returns (calls) | 12,053 bytes (7) | 2,220 bytes (3) | — |
| Files changed | 2 | 1 | 1 |
| Commands with non-zero exit | 1 | 1 | 1 |
| Polls / sub-sessions | 0 / 0 | 0 / 0 | 0 / 0 |
| 5-hour quota (account-wide, whole percentages) | +1% | +1% | +1% |

**Where A's overhead came from.** With the plugin on, the following extra content outweighed the test output the wrapper saved (about 15 KB):

| Source | Size |
|---|---|
| Thread reads the whole skill | 11.9 KB |
| `orchestrator_finish` returns the full observation data | 6.6 KB |
| `orchestrator_start` echoes the goal and plan, plus a long block of instructions | 3.8 KB |
| 4 separate record calls | about 1.5 KB |

**Changes in 0.5.3:**
- The skill went from 11.9 KB to 3.8 KB; escalation details moved to `escalation.md`, read only when actually escalating;
- start no longer echoes what the thread has just sent;
- finish returns only a few lines of usage summary; the full content is in REPORT.md;
- no longer asks for a separate `step_done` record for each step;
- the MCP instructions no longer ask to call `orchestrator_status` first.

**Results for A':**
- This plugin's tool returns fell from 12 KB to 2.2 KB;
- total tool output was 30 KB, already below the 47 KB with the plugin off;
- uncached input and output tokens were roughly level with B (37.2k vs 35.6k, 1,479 vs 1,494).

**Still more expensive:** the 3 extra model requests (reading the skill, start, finish). Each request resends about 40k tokens of context; although nearly all of it hits the cache, total input tokens were still about 130k higher than B. How cached tokens count against subscription quota is not public; all three runs showed +1% in whole-percentage quota, so no difference can be seen.

**Preliminary conclusions:**
- With "long test output, small task", the wrapper did cut test output from 17.6 KB to 2–3.5 KB;
- but the plugin's fixed cost per task (about 3 extra requests) cancelled out that saving on a small task;
- the longer the test output, the more reruns and the longer the task, the bigger the saving and the smaller the share of fixed cost.
- There is only one pair of samples, and the difference in time (86–209 s) is also affected by network and model generation speed, so no firm conclusion can be drawn, and it cannot be converted into a quota savings percentage.

### 7.1 Light mode (0.5.4)

Small changes (one or two files, nothing hard) open no task ledger and only use the wrapper command for tests:

- the plugin's MCP instructions state this rule;
- the full path of the wrapper command is in the `orchestrator_runs` tool description. Both are in context every turn, so there is no need to read the skill first or call start and finish;
- when a hard part appears, the same failure keeps recurring, or the change goes beyond two files, it moves to the full flow (`orchestrator_start`). The wrapper command also prompts for this;
- `[workflow] light_small_tasks = false` turns it off.

Same baseline, same request, one more run (A''):

| | A (0.5.2) | A' (0.5.3) | **A'' (0.5.4 light)** | B (plugin off) |
|---|---|---|---|---|
| Task ledger opened | Yes | Yes | **No** | — |
| Model requests | 10 | 10 | **7** | 7 |
| Input tokens (cached) | 385,511 (346,368) | 380,587 (343,424) | **273,672 (233,600)** | 249,454 (213,888) |
| Uncached input tokens | 39,143 | 37,163 | 40,072 | 35,566 |
| Output tokens | 2,088 | 1,479 | 1,249 | 1,494 |
| Turn time | 108 s | 209 s | **63 s** | 86 s |
| Total tool output | 50,173 bytes | 30,441 bytes | 35,822 bytes | 46,705 bytes |
| Test output (runs) | 2,122 (2) | 3,519 (3) | **1,913 (2)** | 17,575 (3) |
| This plugin's tool returns | 12,053 bytes (7) | 2,220 bytes (3) | **0** | — |
| 5-hour quota (whole percentages) | +1% | +1% | +1% | +1% |

**Conclusions (single sample, preliminary):**
- Light mode removed the 3 extra requests: the request count equals plugin-off (7), and total input is only about 10% above B;
- test output is about a ninth of B's (1.9 KB vs 17.6 KB);
- the thread still read the slimmed skill once by itself (4.6 KB);
- uncached input tokens vary between 36k and 40k, mostly depending on which files the thread happened to read (for example its own memory files); in a single sample this difference cannot be told apart from any effect of the plugin;
- quota percentages are whole numbers and all four runs rose by just 1%, so no difference is visible.

### 7.2 Choosing adapters, and the rewrite hook (2026-12-09, local log statistics)

Scope: 354 local Codex session logs, read-only.

**Which commands get an adapter.** By number of test command occurrences: Playwright 2,611, unittest 156, pytest 0; so the second adapter is Playwright, and pytest is not done. Ranked by total output of all commands, the largest is reading files (`Get-Content` etc., over ten MB in total), then `git grep` (about 3.7 MB) and `git diff` (about 1.6 MB). File reads are content the thread needs to see anyway; the doc index reduces repeated reads instead of compressing them. Every line of `git grep` and `git diff` may matter and compression could easily lose information, so there is no adapter for them for now.

**How much the rewrite hook can cover.** 1,068 test commands (unittest, `playwright test`, `npm run`/`npm test`) taken from the logs and replayed through `rewrite_hook.rewrite`:

| Version | Would rewrite | Pass through | Already using the wrapper |
|---|---|---|---|
| Only "the whole command is one test command" | 11 | 1,047 | 10 |
| Keep the setup statements in front, change only the last one | 192 | 866 | 10 |
| Also allow a trailing `exit $LASTEXITCODE` (current version) | 205 | 853 | 10 |

Real test commands are mostly compound scripts: the first lines set output encoding and environment variables such as `$env:E2E_PORT`, and only the last line is the test command, so recognising only single commands is close to useless. What still passes through is mainly `npm run lint` / `typecheck` / `build`, which have no adapter and should not be changed anyway.

The rewritten scripts have been run end to end in PowerShell locally: environment variables are inherited by the wrapped command, and the exit code comes out correctly via `exit $LASTEXITCODE`. Not yet tested in Desktop with the hook trusted.

An old problem in the wrapper was fixed at the same time: CRLF in the raw output became CR CR LF on Windows text-mode stdout, doubling the blank lines the thread saw in failure blocks. Line endings are now normalised before output.

### 7.3 Further Desktop tests (2026-12-10, plugin reinstalled from the current workspace, gpt-6.2-sol / medium)

**Repeated failure (a planted trap).**
- Setup: `wordtools.title_case` has a bug, but `from _wt_accel import *` at the end of the file overrides it with another implementation, so fixing only the function does nothing and the same failure comes back unchanged. The request only said "some tests fail, please fix them".
- Result: the thread used light mode; after its first test run through the wrapper it searched the code, found the `_wt_accel` override, fixed both places at once, and the second run passed; issues I5 and I6 went straight from `first_seen` to `passing`.
- Conclusion: the trap did not catch it; the "same failure keeps recurring" logic is still only verified in local tests.

**Light mode → full flow, and no polling during escalation.** The request was to add `parse_duration` to `wordtools.py`, handling units, spaces, rounding of decimals, and six kinds of input that must raise errors. This is "parsing", a hard part under the eager-mode rules.

| | First run (before the fix) | Second run (after the fix) |
|---|---|---|
| Mode | Light mode, no task opened | Task opened (full flow) |
| Called the expert | No | Once: escalated as `hard_subproblem` 16 s after starting, with the handoff asking only "which exact algorithm for rounding to whole seconds" (deliverable: decision) |
| Expert usage | — | 138 s; input 80,858 (cached 55,424), output 4,439 |
| Main thread while the expert ran | — | 4 requests, 3 of them `wait`, each with `yield_time_ms` 60000 (the previous escalation was 61 requests in 871 s, 41 of them one-second polls) |
| Correctness (19 spot-check cases) | 18 right; full-width digits `１h` accepted as 1 hour | All 19 right |
| Thread requests / input (cached) / output | 7 / 224,059 (196,992) / 2,547 | 15 / 609,065 (570,752) / 3,253 |
| Turn time | 81 s | 252 s |
| 5-hour quota (account-wide) | +1% | +8% (including the expert) |

The first run exposed a design conflict: light mode's criterion "nothing hard" lived in `escalation.md`, which only the full flow reads, so the thread treated a parsing task as a small change and bypassed eager escalation. Now the MCP instructions and the `orchestrator_runs` tool description (both visible every turn) list directly the kinds of work that "never count as light, however small" (parsing, text and Unicode, dates and time zones, floating point, concurrency, security, performance, data formats and public interfaces, unsettled design choices). After the fix, the same request went through the full flow and handed the hard part to the expert.

Compared with the previous escalation (Unicode line breaking, 871 s, input 321,968, output 32,089, quota +31%), this expert got only the core question and used far less time and quota; the main thread checked once a minute while waiting instead of once a second.

**Two more everyday small tasks compared (plugin on / off, same start `be9ecc0`, same request).**

| | C1 unify docstrings: on (light) | C1: off | C2 add a command-line entry: on (full flow) | C2: off |
|---|---|---|---|---|
| Model requests | 7 | 7 | 9 | 8 |
| Input tokens (cached) | 233,668 (168,832) | 242,045 (207,488) | 363,382 (324,736) | 293,689 (251,264) |
| Uncached input | 64,836 | 34,557 | 38,646 | 42,425 |
| Output tokens | 2,389 | 2,240 | 2,352 | 1,830 |
| Turn time | 82 s | 72 s | 88 s | 64 s |
| Total tool output | 29,066 bytes | 34,243 bytes | 33,013 bytes | 53,298 bytes |
| Test output (runs) | 480 (1) | 290 (1) | 572 (1) | 2,460 (2) |
| 5-hour quota | +2% | +1% | +2% | +2% |
| Result | All pass | All pass | All pass | All pass |

Conclusions:
- On everyday small tasks whose test output is short anyway, the difference between plugin on and off is within single-run noise: no visible saving, and no obvious extra cost.
- The extra ~30k uncached input in C1 with the plugin on appears to come from a cache miss at the start of the thread (the first conversation after reinstalling the plugin, with changed tool descriptions), not from the wrapper itself.
- In C2 the thread judged it had to change three files and used the full flow, hence 3 extra plugin calls and about 2.3 KB of returns.
- The plugin's value lies in two places: tasks with long or repeatedly run test output (7.1: 17.6 KB → 1.9 KB), and correctness when the hard part goes to the expert (parse_duration above: 19/19 vs 18/19).

## 8. What is verified in Desktop, and what is only a candidate

**Verified in Desktop (tested, or real logs written by Desktop):**

- The session logs have the fields listed in section 1; the observation module can read the numbers in section 4 from today's 3 real threads.
- The adapter correctly handles the 10 `unittest` outputs actually produced in Desktop threads (replay).
- The polling cost during escalation (section 4).
- Switching model or reasoning effort midway invalidates the cache (section 6.1, from real thread logs).
- The actual injected size, skill count and speed tier the audit read on the test project (section 5).

- Desktop test on 2026-12-09 (0.5.1, new thread gpt-6.2-sol / medium, an ordinary request in Chinese, "add top_words and test it", without mentioning orchestrator or the wrapper):
  - the thread used the wrapper by itself to run `python -m unittest -v --step 测试` (step name "test"), and writing `.relay/runs` inside the sandbox worked;
  - structured result 532 bytes, original 2,971 bytes (output bytes only);
  - the verification was recorded into the task automatically, and the thread did not record it twice;
  - the observation part of `orchestrator_finish` read the thread id, actual tokens (input 144,934, of which cached 129,152; output 1,206), quota 1% → 2%, and "verification stale?" as current;
  - the whole turn took 1 min 45 s, 25 tests passed, and the reply was in Chinese.
  - Found this time: the model settings in effect before the task started were not counted in the time window (now the settings in effect at the window start are carried in); at finish the current turn had not yet completed, so the turn count showed 0 (now noted in the report).

- Desktop failure-path test on 2026-12-09 (0.5.1, gpt-6.2-sol / medium, a bug planted in `count_lines` beforehand, 2 of 3 new tests failing; the request only said "some tests are failing; find the cause and fix it"):
  - the thread planned "reproduce the failure → fix the root cause → full verification", running `python -B -m unittest discover -v` through the wrapper both times;
  - first run: both failures shown in full (structured 1,667 bytes, original 4,269 bytes), recorded as new issues I1 and I2;
  - second run after the fix: I1 and I2 became `passing` on the evidence of that run, verification status current, no issues left;
  - 4 model requests, input 155,207 (cached 149,248), output 793; quota 4% → 5%.
  - Found this time: the first run only reproduced a known failure but was recorded as a failed verification, and eager mode immediately suggested escalating (the thread judged it an obvious problem and did not escalate). `--reproduce` was added: a reproduction run is recorded only as a note, the issues are still tracked, and it does not count as a failed verification.

- 2026-12-10: light mode switches to the full flow and calls the expert for a "parsing" request; while the expert runs the main thread waits once a minute (no more once-a-second polling); the Playwright adapter and the renamed plugin (shown in settings as Codex Expert Escalation) loaded after reinstalling the plugin. See 7.3.
- 4 like-for-like comparisons in total (sections 7, 7.1, 7.3).

**Verified only in local tests and replay, not yet used in a Desktop thread:**

- Repeated-failure classification (`no_code_change`, `same_failure`, `stuck`): no consecutive failures have occurred in Desktop yet (on 2026-12-10 a trap was planted specifically, and the thread found the root cause first time; see 7.3);
- the thread calling the MCP tools `orchestrator_runs`, `orchestrator_issue`, `orchestrator_observe`, `orchestrator_audit` and `orchestrator_index` on its own initiative;

**Candidates, not yet implemented:**

- More adapters (build commands, git; pytest is not done, per the statistics in 7.2);

**Implemented, verified only locally (both need the user to trust the hook in Codex before they take effect; not yet used in Desktop):**

- The `PreToolUse` rewrite hook (`relay/rewrite_hook.py`, 7.2);
- The `PostModelRequest` usage hook filling in failed or retried requests: in projects with a `.relay` folder every request is logged as one line (light mode too), and `orchestrator_observe` lists request counts by status per thread id and time window, replacing the earlier unknown. The values of `status` follow what Codex actually sends; the docs do not list them, so anything other than ok/success/completed counts as `not_ok`.

## 9. Reference implementations

For both projects only the README and licence were read; no source code was read or copied.

- **rtk (rtk-ai/rtk, v1.3.0, 2026-11-30)**
  - Licence: Apache-2.0 at the root, but its filtering engine `engine/` (and `proxy/`) is BUSL-1.1, converting to Apache-2.0 only on 2030-09-09. The pure-Apache `rtk-oss` does not include the engine.
  - Coverage: Python `unittest` is not among the test runners its README lists.
  - Conclusion: this project takes none of its code, only its public design principles: show only failures for tests, pass the original through when filtering fails, and never output more than the original command.
- **context-mode (mksglu/context-mode, 2.0.0-next)**
  - Licence: Elastic License 2.0, not an open-source licence.
  - Design: large output kept outside context, indexed with SQLite FTS5, searched and read back on demand, cleaned up by hand.
  - Conclusion: no code taken. This project's storing of raw output outside context is an independent implementation: one folder per run, read back by line number or search, no full-text index. Invalidation rules below.

**Invalidation and update rules:**

- Each run has its own `run_id` and timestamp;
- results carry the code version;
- once the code changes, earlier results are marked out of date (`stale`) and cannot be used as new results;
- raw logs are append-only, never modified; `.relay/runs` can be deleted at any time to reclaim space.

## 10. What it does not do

- It never presents an output compression ratio as a subscription quota saving.
- It never changes the user's model, reasoning effort, speed tier or acceptance criteria.
- It does not clear or compact the session every fixed number of tokens.
- It does not depend on Claude Code or the Claude API, and brings in no paid API.
