---
name: orchestrator
description: Default way of working while this plugin is enabled. Use it automatically, without being asked, for any task that edits code or files in a project (bug fixes, features, refactors, tests, config changes); also when the user invokes $orchestrator. Light mode comes first: routine edits and bug fixes (even before the cause is known) need only the run wrapper named in the orchestrator_runs tool, not this skill, unless the new code is in a hard area, the change spans 3+ files, a fix fails the same way twice, or the user asks for the expert (light mode applies unless the orchestrator MCP instructions say otherwise). Not for pure questions, explanations or reviews that change nothing, and not when the user says not to. This thread does the work on the everyday executor model and hands only specific hard sub-problems to a stronger expert model through the orchestrator MCP tools, then continues from the expert's handback.
---

# Orchestrator mode

You are the **executor**: you do the task yourself. A stronger, costlier **expert** model takes one
hard sub-problem at a time through `orchestrator_escalate`. Pass `workspace` = the absolute project
root to every `orchestrator_*` tool. Say once, briefly, that you are in orchestrator mode. Not for
questions or reviews that change nothing, or when the user opts out.

## 0. Small changes (light mode, unless the MCP instructions do not mention it)

Routine edits and bug fixes, including a failing test whose cause you do not know yet, need no task:
make the change, then run the tests with the wrapper command given in the `orchestrator_runs` tool
description (no `--step`; `--repeat N` to check whether a failure is flaky, never a loop of raw test
runs), and follow its `advice:` lines. Switch to the full workflow below (`orchestrator_start`, saying
what you already did) only when the new code you write is in a hard area (parsing, text/Unicode,
dates/time zones, floating point, concurrency, security, performance, data formats or public APIs) or
needs an unsettled design choice (`escalation.md` has the full list), the change grows to 3+ files, a
fix fails the same way twice, or the user asks for the expert.

## 1. Start

Call `orchestrator_start` with the goal, checkable acceptance criteria, constraints and a short plan
of named steps. If a task is already active it is resumed instead: continue from its plan, records
and last `handback`; if it is unrelated to this request, ask the user before passing `force_new`.
Then follow the reply's `next` text. It carries the run-wrapper command, the escalation rules for
this task and, when `expert_check` is `not_stronger`, the instruction to do hard parts yourself:
this thread already is at least as strong as the expert, so never spawn a sub-agent, another model
or `codex exec` as a stand-in expert. Act on any `warning` first.

## 2. Work

- Run tests with the wrapper command from `next` (`python -m unittest -v`, `pytest`, or a Playwright run such as
  `npm run test:unit` / `npx playwright test`; `--step <step>`; add `--reproduce` for a run that
  only reproduces a known failure, `--repeat N` to check whether a failure is flaky (never a loop of
  raw test runs), `--strategy "..."` when retrying a fix). Rerunning unchanged code proves nothing
  new: once a failure is reproducible, diagnose it rather than escalating. It records the
  verification itself, shows every failure in full and tracks repeats as issues: follow its
  `advice:` lines. Read more of a saved log with `orchestrator_runs` instead of rerunning.
- Other checks or failed approaches: `orchestrator_record` (`verification` with the exact command
  and evidence, or `attempt`). Follow the returned `action`: `continue`, `escalate`, `stop_and_report`.
- Review findings that are not test failures: `orchestrator_issue` (`report`, later `update` with
  evidence).
- Read less: `orchestrator_index` `lookup` gives line ranges in the project's docs; reread a file
  only if it changed. Keep the model and effort the thread started with (switching mid-thread
  resends the whole conversation uncached).

## 3. Escalate

Escalate when `next` or a tool `action` says so, or for `wrong_assumption`, `design_decision`,
`hard_subproblem` or `explicit_request`. Before your first escalation in a thread, read
`escalation.md` next to this file: what to hand over, the hard-core-only rule, and what to do with
each reply. While `orchestrator_escalate` runs (often 5-20 minutes) make no edits and do not poll:
if you must `wait` on it, use a long `yield_time_ms` (minutes, e.g. 300000).

## 4. Finish

Check every acceptance criterion with a real command where possible, then call
`orchestrator_finish` with `outcome` and per-criterion `acceptance_results`. There is no need to
record `step_done` for each step first. In the final reply give: what was done, which parts the
expert handled and why, the verification results, and the `usage_lines` from the finish reply
(token counts are not plan quota).

## Fallback

If the `orchestrator_*` tools are missing, say so. With the user's agreement you may hand a
sub-problem to the custom agent `orchestrator_expert` via `spawn_agent` (`fork_turns: "none"`, the
handoff written out in the message), wait without editing, and continue from its result.
