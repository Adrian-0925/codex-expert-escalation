# Escalating to the expert (read before your first escalation in a thread)

## When

The start reply's `next` says which mode this task uses.

- **Eager** (default): before writing code for a step, check it for a hard part: a subtle algorithm
  or tricky edge cases (text and Unicode, dates and time zones, floating point, parsing),
  concurrency, security or auth, data formats or public APIs others depend on, performance, an
  unfamiliar library or protocol, or a choice the user did not settle. If it has one, or you are
  unsure, escalate that part before trying it. A first failed verification returns `escalate`: fix
  it yourself only if the output shows an obvious slip (typo, missing import, wrong path).
- **Balanced**: the first failed attempt at a step is yours; escalate when `orchestrator_record`
  says so (second failure), or for the reasons below.

Reasons: `repeated_failure`, `wrong_assumption` (something the plan relied on is missing or
different), `design_decision`, `hard_subproblem`, `explicit_request` (the user asked).

## What to hand over

- **Only the hard core, never the whole feature.** Ask for the smallest piece that holds the
  difficulty: one helper with a stated signature, or a decision. Say in `notes` which parts you
  will write yourself. You keep plain loops, glue code, parameters, I/O, formatting, error
  messages, tests and verification. Example: for "wrap text by display width" the expert writes
  the function that splits text into unbreakable units and applies the line-start punctuation
  rule; you write the line-filling loop, newline handling, trailing-space trimming and tests.
- One sub-problem per escalation, complete enough that the expert need not explore: precise
  `question`, `completed` work, `failed_attempts` and what each showed, `blockers` with evidence,
  `relevant_files`, `verification_commands`, and `deliverable` (`patch` = expert edits code,
  `decision` / `diagnosis` = read-only advice).
- Spend the budget (`escalations_remaining`) on the hardest parts first.

## While it runs

- **Exec backend** (default): the call blocks until the expert is done. You are the only other
  writer, so make no edits. Do not poll: wait with a long `yield_time_ms` (measured: polling every
  second cost 61 model requests and ~3 million input tokens during one 14-minute expert run).
- **Native backend**: the reply has `status: "approved"` and `spawn` settings. Spawn exactly that
  agent, wait, make no edits, then call `orchestrator_handback` with its JSON result.

## The reply's `action`

- `continue_from_handback`: you are the executor again; do not redo the expert's work. Run
  `handback.verify_commands`, then follow `handback.next_steps` and the expert's `decisions`. If a
  `handback.replan_if` sign appears, escalate again (budget permitting) instead of improvising.
- `continue_yourself` (`single_model` or `skipped_not_stronger`): no expert ran, no budget used.
  Do the step yourself; do not retry or spawn a stand-in. Tell the user the `tell_user` sentence.
- `continue_yourself_or_stop`: no expert ran (plan rate limit). Continue if tractable, else report.
- `inspect_then_decide`: no usable result. Check `git status` / `git diff` for partial edits, then
  continue or report. Do not resend the same question.
- `stop_and_report` / `refused`: budget used up or blocked. Report what is done, what is blocked
  and the expert's `open_questions`. Never loop.
