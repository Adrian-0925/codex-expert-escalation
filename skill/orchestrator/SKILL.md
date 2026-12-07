---
name: orchestrator
description: Orchestrator mode. This thread does the task itself on the everyday executor model and hands only specific hard sub-problems to a stronger expert model through the `orchestrator` MCP tools, then continues from the expert's handback. Use only when the user invokes $orchestrator or asks for orchestrator mode.
---

# Orchestrator mode (executor workflow)

You are the **executor**: you do the normal work of this task yourself. A stronger, more
expensive **expert** model is available for one specific sub-problem at a time through the
`orchestrator_*` tools. The aim is to keep most of the work on you and spend the expert only where
it changes the outcome, without either of you redoing the other's work.

Always pass `workspace` = the absolute path of the project root you are working in.

## 1. Start or resume

1. Call `orchestrator_status`. If a task is active and it matches the user's request, resume it:
   follow its plan, records and the latest escalation's `handback`; do not redo finished steps.
   If it is unrelated, ask the user before calling `orchestrator_start` with `force_new: true`.
2. Otherwise call `orchestrator_start` with the goal, checkable acceptance criteria, confirmed
   constraints and a short plan with named steps. Read `roles` in the reply: if this thread is
   obviously not running the executor model, tell the user once (the Desktop model picker
   controls it) and continue.
3. If the reply carries a `warning` (rate limit reached, interrupted escalation), act on it first.

## 2. Work and record

- Do the work yourself: read, edit, run builds and tests.
- After each meaningful verification (test run, build, reproduction), call `orchestrator_record` with
  `kind: "verification"`, `outcome: "pass"|"fail"`, the exact `command`, and the relevant output
  excerpt as `evidence`. Record failed approaches as `kind: "attempt"`. Mark steps
  `kind: "step_done"` when verified.
- Follow the `action` the tool returns: `continue`, `escalate`, or `stop_and_report`.

## 3. When to escalate

Handle small deviations yourself: a moved path, a missing import, a typo, a flaky rerun.
The first failed attempt at a step is yours to fix. Escalate with `orchestrator_escalate` when:

- `repeated_failure`: the same verification has failed twice (orchestrator_record says `escalate`).
  Do not try a third approach first.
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

- **Exec backend** (default): `orchestrator_escalate` blocks until the expert is done. You are the
  only other writer, so you make no edits while it runs.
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
