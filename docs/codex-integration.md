# Codex Desktop integration: environment, capability checks and choice of approach

> [中文](zh-CN/codex-integration.md).
>
> Written before the project was renamed, so it keeps the names of the time: the `relay` server, `relay_*` tools, `$relay`, `relay_expert` and `~/.codex/skills/relay` became, from 0.3.0, the `orchestrator` server, `orchestrator_*`, `$orchestrator` and `orchestrator_expert`, provided by the plugin `orchestrator@codex-orchestrator`.

Checked on: 2026-12-07. Evidence levels as in [research-antigravity.md](research-antigravity.md): [Docs] [Measured] [Inference] [Unverified].
Unless stated otherwise, "Measured" means a local check **with no model call** (config loading, offline rendering of the model-visible prompt input, protocol handshakes).

## 1. Actual environment

| Item | Result | Evidence |
|---|---|---|
| Same machine for the development agent and Desktop | Yes. Codex Desktop is installed locally and `%USERPROFILE%\.codex` is readable | [Measured] |
| WSL / container / remote | No. Native Windows, PowerShell 5.1 + Git Bash | [Measured] |
| Desktop OS | Windows 11 Home 10.0.26100 (x64) | [Measured] |
| Codex Desktop | MSIX package `OpenAI.Codex` 26.1201.5006.0 | [Measured] `Get-AppxPackage` |
| Codex runtime bundled with Desktop | `codex-cli 0.174.0-alpha.17` (`app\resources\codex.exe` in the package, and `%LOCALAPPDATA%\OpenAI\Codex\bin\<hash>\codex.exe`) | [Measured] `--version` |
| Separately installed Codex CLI | npm global `codex-cli 0.171.0`, **a different version from the one bundled with Desktop** | [Measured] |
| Sign-in | ChatGPT subscription sign-in (`codex login status` → "Logged in using ChatGPT") | [Measured] |
| Available models | The local model catalogue lists `gpt-6.2-sol` ("go-to"), `gpt-6.2-astra` ("most capable") and others, all supporting efforts low…max/ultra | [Measured] `models_cache.json` / spawn_agent tool description |
| Python / Git | Python 3.13, Git 2.54 | [Measured] |

The default role mapping was set accordingly to `executor_model = gpt-6.2-sol`, `expert_model = gpt-6.2-astra`, in the configuration rather than the code.

The machine's existing Codex custom agents (6 of them, such as architect and debugger) and a disabled `codex-orchestrate` skill were left alone; this project does not depend on them.

## 2. Codex capability checks

| Capability | Conclusion | Evidence |
|---|---|---|
| Custom sub-agents with their own model and reasoning effort | **Yes.** After installing `relay_expert.toml`, the model-visible `spawn_agent` description shows the role pinned to `gpt-6.2-astra`, effort `high`, not changeable | [Docs] subagents page; [Measured] `codex debug prompt-input` |
| Can a full-history fork switch model | **No.** With `fork_turns` set to all (the default) the child inherits the parent's model and effort and accepts no override; switching model requires `fork_turns: "none"`, i.e. the sub-agent gets none of the parent conversation | [Measured] tool description in `codex debug prompt-input` |
| When sub-agents may be spawned | The model only spawns a sub-agent when the user or an applicable AGENTS.md / skill explicitly asks for it | [Measured] as above |
| Files shared between sub-agent and parent | Same workspace and file system; changes are visible immediately → a single writer must be ensured by the workflow | [Measured] as above |
| Can budgets / retry limits be enforced natively | There are settings for sub-agent concurrency and depth, but nothing native for "escalations per task" or "failures per step"; these can only go in instructions | [Docs] subagents page; [Inference] |
| MCP (stdio) in Desktop | Desktop, CLI and IDE share `[mcp_servers.*]` in `~/.codex/config.toml`; `tool_timeout_sec` defaults to 60 s and is adjustable | [Docs] MCP page |
| Can Codex load the relay MCP server | Yes. `codex mcp list` shows `relay … enabled`; the server's instructions appear in the offline-rendered prompt input, showing it started and completed the handshake | [Measured] |
| How MCP tools are presented | In this version (code mode) MCP tools are deferred nested tools, called through `tools` / `ALL_TOOLS` in `functions.exec`, not in the top-level tool list | [Measured] `codex debug prompt-input` |
| Skill | Loaded once installed in `~/.codex/skills/relay`; `allow_implicit_invocation: false` keeps it out of the automatic list so it can only be called explicitly with `$relay` (set to true it appears in the list; verified) | [Measured] |
| Can hooks switch the current thread's model | **No.** The docs offer no hook output that changes the current model; `PreModelRequest`/`PostModelRequest` are diagnostic only. Hooks can block tool calls, add context, rewrite PreToolUse input, and continue on Stop | [Docs] hooks page |
| Can hooks observe usage | `PostModelRequest` input includes `token_usage`, `model`, `agent_type` (the event exists in this binary). This project provides an optional usage hook | [Docs] hooks page; [Measured] the version has the event; field shape [Unverified] |
| Model-switch boundary in App Server | `turn/start` can carry `model` / `effort` overrides, which become the thread's default for later turns; so switching happens at **turn boundaries**, never mid-turn | [Docs] app-server page |
| Can an external client take over a thread Desktop is running | Not covered by the docs. "Can resume a thread" does not mean it can safely take over one Desktop is running; this project does not do that and never touches Desktop's private databases | [Docs] not covered; avoided by design |
| Reading subscription quota | `account/rateLimits/read` on `codex app-server` returns the used percentage, window length and reset time of each window in the plan, with no model call | [Docs] app-server page; [Measured] |
| `codex exec` reuses the subscription sign-in | Yes. The expert command sent a request locally with the ChatGPT sign-in and was refused with "usage limit reached" (showing auth and the request path work) | [Measured] |

## 3. Choice of approach

**A. Native custom sub-agent + skill.** Can give the expert a different model, and Desktop shows the sub-agent thread. Downsides: budgets, failure counts and loop limits can only live in prompts, with no enforcement in code; the server cannot see the sub-agent's token usage; and the sub-agent can spawn agents of its own.

**B. Local MCP helper server (the core of this project).** The `relay` server keeps state, budgets, handoff files and usage records, and refuses in code anything over budget, a duplicate escalation in progress, recursive escalation from the expert, and so on. The expert has two backends:

- `exec` (default): the server runs `codex exec --json -m <expert_model> -c model_reasoning_effort=<…>`, so model and effort are fixed by command-line arguments; expert tokens are taken exactly from the event stream; the relay server and sub-agents are disabled in the expert session (no recursion); `--output-schema` constrains the expert's output to structured JSON. The main thread waits until the tool call returns, so there is only ever one writer.
- `native`: the server approves the escalation and writes the handoff file; the main thread spawns the `relay_expert` sub-agent with the returned parameters (`fork_turns: "none"`), waits for it to finish, then reports the result back with `relay_handback`. The expert thread is visible in Desktop, but its token usage is not.

Why `exec` is the default: the model choice is guaranteed (and checkable) through command-line arguments, usage can be recorded exactly, and budgets are enforced in code. `native` is kept as an alternative over the same state layer, to compare once tested.

**C. Modifying the client.** Unnecessary: A/B already cover the need, and changes to the Desktop package or private databases could break with every update and cannot be safely undone. Not used.

## 4. Who decides the main thread's model

The executor model is the current Desktop thread itself. Codex has no interface for an MCP server or hook to change the current thread's model (see the table above), so the executor is whatever the user selects in the Desktop model picker (`gpt-6.2-sol`, effort medium, suggested). `relay_start` tells the thread which executor the configuration expects, but **does not enforce it**. With the usage hook enabled, the report lists requests and tokens by actual model so this can be checked afterwards.

## 5. Points not yet tested in Desktop (need model quota)

1. Whether an explicit `$relay` in Desktop injects the skill body (the offline renderer treats `$relay` as plain text, so this cannot be verified offline).
2. Whether calling an MCP tool that lasts several minutes (while the expert runs) from `functions.exec` in code mode is stable, and whether `tool_timeout_sec = 3600` takes effect.
3. Whether the MCP server started by Desktop can in turn start `codex exec` under the Windows sandbox (`elevated`).
4. `native` backend: whether `relay_expert` actually runs as astra/high (the tool description says so, but it has not been run).
5. The actual fields of `token_usage` in the usage hook.

Update: points 1–3 were confirmed in Desktop during the 2026-12-07 acceptance (see [acceptance-baseline.md](acceptance-baseline.md): skill injection, a ~70 s MCP call in code mode, `codex exec` under the Windows sandbox). Points 4 and 5 were confirmed on 2026-12-10 (see section 7.4 of [quota-optimisation.md](quota-optimisation.md)): the native sub-agent ran as gpt-6.2-astra / max, and the usage hook's actual fields were recorded.
