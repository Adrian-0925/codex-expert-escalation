---
name: orchestrator
description: Default way of working while this plugin is enabled. Use it automatically, without being asked, for any task that edits code or files in a project (bug fixes, features, refactors, tests, config changes); also when the user invokes $orchestrator. Not for pure questions, explanations or reviews that change nothing, and not when the user says not to. This thread does the work on the everyday executor model and hands only specific hard sub-problems to a stronger expert model through the orchestrator MCP tools, then continues from the expert's handback.
---

# Orchestrator mode (executor workflow)

You are the **executor**: you do the normal work of this task yourself. A stronger, more
expensive **expert** model is available for one specific sub-problem at a time through the
`orchestrator_*` tools. The aim is to keep most of the work on you and spend the expert only where
it changes the outcome, without either of you redoing the other's work.

Always pass `workspace` = the absolute path of the project root you are working in.

## 0. When this applies

While the plugin is enabled this is the default for every task that edits code or files, whether
or not the user typed `$orchestrator`. Say once, briefly, that you are working in orchestrator mode.
Do not use it for questions, explanations or reviews that change nothing, and stop using it in this
thread if the user says so. A follow-up message in the same thread that continues the same work
resumes the same task (step 1); do not start a new task for each message.

## 1. Start or resume

1. Call `orchestrator_status`. If a task is active and it matches the user's request, resume it:
   follow its plan, records and the latest escalation's `handback`; do not redo finished steps.
   If it is unrelated, ask the user before calling `orchestrator_start` with `force_new: true`.
2. Otherwise call `orchestrator_start` with the goal, checkable acceptance criteria, confirmed
   constraints and a short plan with named steps. Read `roles` in the reply: if this thread is
   obviously not running the executor model, tell the user once (the Desktop model picker
   controls it) and continue.
3. If the reply carries a `warning` (rate limit reached, interrupted escalation), act on it first.
4. Read `expert_check` in the reply. `not_stronger` means this thread already runs a model and
   effort at least as strong as the expert (for example the expert's own model at the same or
   a higher effort): escalating would be a downgrade, so do the hard parts yourself and tell the
   user once. Even if the user asked for "the expert", this thread already is it: never spawn a
   sub-agent, start another model or session, or run `codex exec` as a stand-in expert.
   `unknown` means the check could not decide; escalation stays allowed.

## 2. Work and record

- Do the work yourself: read, edit, run builds and tests.
- After each meaningful verification (test run, build, reproduction), call `orchestrator_record` with
  `kind: "verification"`, `outcome: "pass"|"fail"`, the exact `command`, and the relevant output
  excerpt as `evidence`. Record failed approaches as `kind: "attempt"`. Mark steps
  `kind: "step_done"` when verified.
- Follow the `action` the tool returns: `continue`, `escalate`, or `stop_and_report`.

### Running tests through the run wrapper

`orchestrator_start` returns `run_wrapper`: the exact command line. Use it for `python -m unittest`
(add `-v` so passes can be confirmed by name) and, if you like, for other commands:

- It runs the command in full, saves the raw log under `.relay/runs/<run_id>/`, and prints every
  failure and error block whole, the counts, skips, all other output verbatim, and the run id.
  Only passing-test lines and progress dots are left out, and only when the summary confirms them.
  Output it cannot parse, or any other command, is shown unchanged. Its exit code is the command's.
- With `--step <name>` it records the verification in the task itself; do not record that run again.
- Add `--strategy "<what is different this time>"` when you retry a fix, so repeats are told apart.
- Add `--reproduce` to a run that only reproduces a failure you already know about, before any fix:
  it is noted (and its failures tracked as issues) but not counted as a failed verification.
- It tracks failures as issues (`issues: new I3; known I1 (no_code_change)`). Follow its `advice:`
  lines: after repeats without new evidence or a new strategy, stop retrying and diagnose, change
  approach or escalate. A failing test's issue becomes `passing` only when a later run shows it.
- To see more of a log, use `orchestrator_runs` (`search` with a query, or `expand` a line range)
  instead of rerunning the command. Always refer to results by run id; never reuse an older run's
  result after the code has changed. `orchestrator_finish` reports whether the last run is stale.
- Review findings that are not test failures: `orchestrator_issue` `report` (a finding already
  reported returns the same id), then `update` with evidence when fixed.

### Reading less

- Project docs: `orchestrator_index` `lookup` with a topic returns file + line ranges (kept current
  by file hash); read only those lines instead of whole README/docs files. Read a file you already
  read again only if it changed.
- Keep the model and reasoning effort the thread started with. Switching either mid-thread makes
  the next request resend the whole conversation without the prompt cache (measured: ~10% cache
  hit after a switch vs ~99.5% without); use an escalation for a harder part instead.
- `orchestrator_audit` reports oversized, duplicated, conflicting or stale instructions and skill
  descriptions. Run it when the user asks about context or cost; it changes nothing.

## 3. When to escalate

`orchestrator_start` returns `escalation_mode` (default `eager`). The `expert_check` rule in step 1
comes first: when the thread is not weaker than the expert, nothing is escalated in either mode.

**Eager** (the default; the user wants the expert used for hard parts):

- Before writing code for a step, check it for a hard part: a subtle algorithm or tricky edge
  cases (text and Unicode, dates and time zones, floating point, parsing), concurrency or races,
  security or auth, data formats or public APIs others depend on, performance, an unfamiliar
  library or protocol, or a choice between approaches the user did not settle.
- If it has one, or you are not sure, escalate that part **before** trying it yourself
  (`hard_subproblem` with `deliverable: "patch"`, or `design_decision` with `"decision"`). Being
  able to write a plausible version yourself is not a reason to skip the expert.
- Escalate only the hard core, never the whole feature. Split it into its own plan step and ask
  for the smallest piece that holds the difficulty: one helper with a stated signature, or a
  decision. Say in `notes` which parts you will write yourself. The easy parts stay with you:
  plain loops and glue code, parameters, I/O, formatting, error messages, tests, verification.
  Example: for "wrap text by display width", the expert writes the function that splits text
  into unbreakable units and applies the line-start punctuation rule; you write the line-filling
  loop, newline handling, trailing-space trimming and the tests.
- On the first failed verification, `orchestrator_record` returns `escalate`: fix it yourself only
  if the output shows an obvious slip (typo, missing import, wrong path); otherwise escalate.
- Keep routine edits, wiring, tests and verification yourself, and stay within the budget
  (`escalations_remaining`); spend it on the hardest parts first.

**Balanced**: handle small deviations yourself; the first failed attempt at a step is yours to fix.

In both modes, escalate with `orchestrator_escalate` when:

- `repeated_failure`: orchestrator_record says `escalate` (balanced: the same verification has
  failed twice). Do not try another approach first.
- `wrong_assumption`: something the plan relied on is missing or behaves differently.
- `design_decision`: you would have to pick between approaches with real consequences
  (data format, public API, concurrency model) that the user or plan did not settle.
- `hard_subproblem`: a self-contained piece you would otherwise be guessing at (a subtle
  algorithm, a race, a security-sensitive change, an unfamiliar protocol).
- `explicit_request`: the user asked for the expert on this point.

One sub-problem per escalation. Make the handoff complete enough that the expert does not
need to explore: precise `question`, `completed` work, `failed_attempts` with what each showed,
`blockers` with evidence, `relevant_files`, `verification_commands`, and `deliverable`
(`patch` when the expert should change code itself, `decision` or `diagnosis` for read-only advice).

## 4. During and after an escalation

- **Exec backend** (default): `orchestrator_escalate` blocks until the expert is done, often 5-20
  minutes. You are the only other writer, so you make no edits while it runs. Do not poll it: if
  the call runs inside a cell you have to `wait` on, wait with a long `yield_time_ms` (minutes, for
  example 300000). Measured in Desktop: polling every second cost 61 model requests and about 3 million
  input tokens during one 14-minute expert run, for nothing.
- **Native backend**: the reply has `status: "approved"` and `spawn` settings. Spawn exactly
  that agent (`agent_type` and `fork_turns: "none"` as given, message as given), wait for it,
  make no edits meanwhile, then call `orchestrator_handback` with its JSON result.
- Then follow the returned `action`:
  - `continue_from_handback`: you are the executor again. Do not redo the expert's work.
    Run `handback.verify_commands`, record them, then follow `handback.next_steps` and the
    expert's `decisions`. If a `handback.replan_if` sign appears, escalate (if budget remains)
    instead of improvising.
  - `stop_and_report`: stop; tell the user what is done, what is blocked, and the expert's
    `open_questions`.
  - `continue_yourself` (status `single_model` or `skipped_not_stronger`): no expert ran and no
    budget was used, because the expert would not be stronger than this thread. Continue the
    step yourself; do not retry the escalation, and do not spawn a sub-agent or another model
    instead. Tell the user the `tell_user` sentence when the reply has one.
  - `inspect_then_decide`: the expert produced no usable result. Check `git status` / `git diff`
    for partial edits, then continue if you can, otherwise report. Do not resend the same question.
  - `continue_yourself` / `continue_yourself_or_stop` (single-model setup or plan rate limit
    reached): no expert ran. Continue alone if tractable, otherwise report.
- Never loop: when the budget is used up (`refused`, `stop_and_report`), report to the user.

## 5. Finish

Check every acceptance criterion with a real command where possible, then call `orchestrator_finish`
with `outcome` and per-criterion `acceptance_results`. In the final reply to the user, include:
what was done, which parts the expert handled and why, the verification results, and the usage
lines from `orchestrator_finish` together with its measurement notes (token counts are not plan quota;
the executor thread's own tokens are not included).

## Fallback

If the `orchestrator_*` tools are not available, say so to the user. If they agree, you may still
hand a sub-problem to the custom agent `orchestrator_expert` with `spawn_agent` (`fork_turns: "none"`,
the handoff written out in the message as sections 1-8 above), wait for it without editing, and
continue from its result. Budget and usage are then not recorded.
