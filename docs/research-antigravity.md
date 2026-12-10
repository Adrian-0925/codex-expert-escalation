# Antigravity Orchestrator research notes (public sources only)

> [中文](zh-CN/research-antigravity.md). Written when the project was called Codex Relay; `relay.toml`, `relay_record` and so on are now `orchestrator.toml` and `orchestrator_*`.

Researched on: 2026-12-07. This file cites only public documentation, public repositories, and source code under an explicit licence; all citations are paraphrased, not copied.

## Evidence levels

| Tag | Meaning |
|---|---|
| [Docs] | Official public documentation |
| [Source] | Public source code (commit and path given) |
| [Release notes] | A CHANGELOG in a public repository (cited for facts only) |
| [Measured] | Obtained by actually running it locally |
| [Inference] | Inferred from the material above, not verified by running |
| [Unverified] | An assumption with no evidence yet |

## Sources

| Id | Source | Version / date | Licence and use |
|---|---|---|---|
| D1 | https://antigravity.google/docs/models/ ("Choose a model", including the Orchestrator section) | Read 2026-12-07 | Official docs, paraphrased |
| D2 | https://antigravity.google/docs/cli/headless/ | Read 2026-12-07 | Official docs, paraphrased |
| S1 | github.com/google-antigravity/antigravity-sdk-python | commit `97c5c53d` (2026-11-18), SDK 0.1.24 | Apache-2.0; read only, no code copied |
| C1 | github.com/google-antigravity/antigravity-cli `CHANGELOG.md` | commit `c639628e` (2026-12-05) | No licence in the repository; facts cited only, no text copied |

**Scope note.** We also did one bounded static string check of the compiled binary in the public wheel. Whether its accompanying Apache-2.0 notice covers text extracted from it cannot currently be confirmed, so those results are **not in this repository** and were not used for the implementation: this project's design rests only on the public material below.

## Confirmed public facts

1. **Two roles, one session.** Orchestrator pairs two models in one session: a planning model explores the codebase, writes the plan and reviews progress; an execution model searches, edits files, and runs builds and tests. [Docs D1]
2. **Not an up-front router.** The docs say it does not classify the prompt first and then pick a model; instead the two models hand control back and forth within the same task, and the handoffs happen inside a single reply. [Docs D1]
3. **Every user message starts with read-only planning.** The planning model resolves ambiguity and writes a concrete implementation plan, including conditions under which to re-plan. Simple questions are answered directly; small follow-ups to steps already agreed get a short plan quickly. [Docs D1]
4. **Re-planning triggers** (as listed in the docs): a verification step fails twice, an interface does not behave as expected, or a design choice comes up that the plan did not settle. Control then returns to the planning model, which looks at the session state and patches the plan. [Docs D1]
5. **Progress review.** The execution model reports progress to the planning model, which then wraps up, continues with the remaining steps, or updates the plan. [Docs D1]
6. **Same-model fallback.** If both roles use the same model and the same thinking level, it runs as a single model with no handoffs. CLI release notes 1.5.17 add that different thinking levels of the same model family still use the two-phase plan-and-execute. [Docs D1, Release notes C1]
7. **Configuration.** The desktop app sets the planning and execution models separately in settings; from CLI 1.5.14, `/model` selects the Planner and Executor and each one's thinking level, saved under `orchestrator` in `settings.json`; from 1.5.15 both default to high. [Docs D1, Release notes C1]
8. **CLI 1.5.10** added Orchestrator for enterprise accounts: one model plans, then hands execution of the plan to another model. 1.5.22 fixed calling `run_workflow` in an Orchestrator session (which the release notes call "plan-and-execute"), showing the mode runs in local CLI sessions. [Release notes C1]
9. **Structured output (headless).** `--output-format json|stream-json`; stream-json events include `init`, `step_update` and `result`; `result` contains `usage` (input / output / thinking / cache_read / total tokens); steps that spawn sub-agents carry `subagent_info`. The docs give **no** field saying which model produced each step, and do not say how Orchestrator handoffs appear in the event stream. [Docs D2]
10. **The SDK and the runtime.** The Python SDK itself contains no planner / orchestrator logic (a search of the whole repository for `orchestrat|planner|replan|handoff` finds no such implementation); the SDK drives sessions over protobuf through a compiled `localharness` binary shipped in the wheel (`_get_default_binary_path_external` in `google/antigravity/connections/local/local_connection.py`). [Source S1]
11. **Generic budgets and stop reasons (SDK level, not specific to Orchestrator).** `localharness.proto` defines `BudgetConfig` (`max_model_calls`, `max_tool_calls`, input/output/total token limits, scope), `TrajectoryStateUpdate.StopReason` (various limits exceeded, `QUOTA_EXHAUSTED`), `SubagentsConfig.max_nesting_depth` (default 1) and `CustomAgent.model` (each custom agent can have its own model). [Source S1] These are generic SDK mechanisms; it **cannot** be concluded from them that Orchestrator uses them. [Inference]

## Answers to the 8 questions

| # | Question | Conclusion | Evidence |
|---|---|---|---|
| 1 | Is the control logic local? | Plan-and-execute runs in local CLI sessions; the SDK source does not contain the logic, which is in the compiled runtime. The implementation is not public. | Release notes C1; Source S1; details [Unverified] |
| 2 | What does planning produce? | A concrete implementation plan plus re-planning conditions; short plans for small tasks, direct answers for questions. The exact format is not public. | Docs D1 |
| 3 | Does the executor get the full history or filtered context? | Public material says both are in the same session and the planner "looks at the session state", pointing to a shared session history; whether there is additional filtering is not public. | Docs D1; [Inference] |
| 4 | Who decides to hand back to the flagship? | The docs only list triggers (two failed verifications etc.) and say handoffs happen automatically; whether the model asks or a program rule decides is not public. | Docs D1; mechanism [Unverified] |
| 5 | How are results, failure evidence and open issues kept at handoff? | Not public. Being one session means the history itself is the record. | [Inference] |
| 6 | When does the flagship hand back? | After writing the (patched) plan it hands to the execution model; after review it wraps up, continues, or changes the plan. | Docs D1 |
| 7 | Retry limits / budgets / termination / single-model fallback | Only "fail verification twice" is public; same model and level runs as a single model. No public phase budgets or escalation limits. | Docs D1, Release notes C1 |
| 8 | What can be carried over? | See the next section | — |

**Why we stopped digging.** The remaining unknowns (the internals of the trigger mechanism, exact review cadence, internal prompts) would not change the choice on the Codex side even if known: Codex Desktop has no extension point for replacing the main thread's model, so we can only work at the level of "hand a sub-task to another model", and the behaviour rules needed at that level are already well defined by the public material.

## Mapping to Codex

| Antigravity mechanism | Carried over? | Counterpart in Codex Relay |
|---|---|---|
| The two roles configure model and effort separately | Yes | `[roles]` in `relay.toml`: `executor_model` / `expert_model` and each one's effort |
| The strong model plans every message, the weaker one executes | **Changed on purpose** | The user's goal is to keep routine work on the second-tier model and use the flagship only for hard parts, so by default the executor (the Desktop main thread) does the work and the flagship steps in on demand. For "plan first", escalate once at the start with `design_decision` and let the expert return a `decision`. |
| The plan carries "when to re-plan" conditions | Yes | `handback.replan_if` in the expert's result; when the executor sees those signs it escalates again rather than improvising |
| Hand back after two failed verifications | Yes | `relay_record` counts per step; the 2nd failure returns `action: escalate` (`max_failed_verifications_per_step`, default 2) |
| Unexpected interface / unsettled design → hand back | Yes (via instructions) | The `wrong_assumption` / `design_decision` reasons of `relay_escalate`, with the skill saying when to use them |
| Executor reports progress, planner reviews | Partly | On escalation the server collects the recorded commands, results and diff into the handoff file; there is no forced review on a schedule (see limitations) |
| Same model and level → single model | Yes | When both roles map to the same model and effort, `relay_escalate` returns `single_model` and starts no expert |
| Shared full session history | **Not carried over** | A Codex sub-thread that forks the full history inherits the parent's model and cannot switch (see codex-integration.md), and it is expensive. Instead: a structured handoff file (8 sections) + the current diff, so the expert sees filtered context |
| Handoff happens automatically within one reply | Partly | exec backend: "hand off → expert → hand back" completes within a single MCP tool call, with no user involvement in the main thread |
| Platform quota / BYOK billing | Not carried over | Depends on Google's account system; this project keeps the ChatGPT subscription sign-in |
| Dependence on specific Gemini/Claude models | Not carried over | Only the role names are kept; model names come from configuration |
