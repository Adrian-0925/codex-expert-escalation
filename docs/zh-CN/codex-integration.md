# Codex Desktop 接入：环境、能力核实与路线选择

> 本文译自英文版 [codex-integration.md](../codex-integration.md)，已同步至 2026-12-10。如有出入，以英文版为准。

> 本文写于项目改名之前，保留当时的名字：文中的 `relay` 服务、`relay_*` 工具、`$relay`、`relay_expert`、
> `~/.codex/skills/relay`，从 0.3.0 起分别叫 `orchestrator` 服务、`orchestrator_*`、`$orchestrator`、
> `orchestrator_expert`，并改由插件 `orchestrator@codex-orchestrator` 提供。

核实日期：2026-12-07。证据等级同 [research-antigravity.md](research-antigravity.md)：【文档】【实测】【推断】【未验证】。
"实测"凡未特别说明，都是**不调用模型**的本机检查（配置加载、离线渲染模型可见的提示输入、协议握手）。

## 1. 实际环境

| 项目 | 结果 | 证据 |
|---|---|---|
| 开发代理与 Desktop 是否同一台机器 | 是。Codex Desktop 安装在本机，`%USERPROFILE%\.codex` 可读 | 【实测】 |
| WSL / 容器 / 远程 | 否。原生 Windows，PowerShell 5.1 + Git Bash | 【实测】 |
| 桌面操作系统 | Windows 11 Home 10.0.26100（x64） | 【实测】 |
| Codex Desktop | MSIX 包 `OpenAI.Codex` 26.1201.5006.0 | 【实测】`Get-AppxPackage` |
| Desktop 内置 codex 运行时 | `codex-cli 0.174.0-alpha.17`（安装包内 `app\resources\codex.exe`，以及 `%LOCALAPPDATA%\OpenAI\Codex\bin\<hash>\codex.exe`） | 【实测】`--version` |
| 单独安装的 Codex CLI | npm 全局 `codex-cli 0.171.0`，**与 Desktop 内置版本不同** | 【实测】 |
| 登录方式 | ChatGPT 订阅登录（`codex login status` → "Logged in using ChatGPT"） | 【实测】 |
| 可用模型 | 本机模型目录列出 `gpt-6.2-sol`（"go-to"）、`gpt-6.2-astra`（"most capable"）等，均支持 low…max/ultra 档位 | 【实测】`models_cache.json` / spawn_agent 工具说明 |
| Python / Git | Python 3.13，Git 2.54 | 【实测】 |

默认角色映射据此设为 `executor_model = gpt-6.2-sol`、`expert_model = gpt-6.2-astra`，写在配置里而不是代码里。

本机原有的 Codex 自定义 agent（architect、debugger 等 6 个）和一个已停用的 `codex-orchestrate` skill 保持不动；本项目不依赖它们。

## 2. Codex 能力核实

| 能力 | 结论 | 证据 |
|---|---|---|
| 自定义子 agent 分别设置模型与推理档位 | **可以**。安装 `relay_expert.toml` 后，模型可见的 `spawn_agent` 说明中该角色显示为模型固定 `gpt-6.2-astra`、档位 `high`，且不可更改 | 【文档】subagents 页；【实测】`codex debug prompt-input` |
| 完整历史分叉能否换模型 | **不能**。`fork_turns` 为 all（默认）时继承父模型和档位、不接受覆盖；要换模型须 `fork_turns: "none"`，即子 agent 不带父会话上下文 | 【实测】`codex debug prompt-input` 中的工具说明 |
| 何时允许派生子 agent | 只有用户或适用的 AGENTS.md / skill 明确要求时，模型才会派生子 agent | 【实测】同上 |
| 子 agent 与父线程的文件关系 | 共享同一工作区和文件系统，改动立即可见 → 必须靠流程保证单写者 | 【实测】同上 |
| 预算 / 重试上限能否原生强制 | 子 agent 并发与深度有配置项，但"每任务升级次数""每步失败次数"之类没有原生机制，只能写进指令 | 【文档】subagents 页；【推断】 |
| MCP（stdio）在 Desktop 中使用 | Desktop、CLI、IDE 共用 `~/.codex/config.toml` 的 `[mcp_servers.*]`；`tool_timeout_sec` 默认 60 秒，可调 | 【文档】MCP 页 |
| relay MCP 服务能被 Codex 加载 | 能。`codex mcp list` 显示 `relay … enabled`；离线渲染的提示输入中出现了该服务的说明，表明服务成功启动并完成握手 | 【实测】 |
| MCP 工具的呈现方式 | 本版本（code mode）中 MCP 工具作为延迟加载的嵌套工具，经 `functions.exec` 的 `tools` / `ALL_TOOLS` 调用，不在顶层工具列表里 | 【实测】`codex debug prompt-input` |
| Skill | 安装到 `~/.codex/skills/relay` 后被加载；`allow_implicit_invocation: false` 使它不进自动列表，只能显式 `$relay` 调用（改为 true 后即出现在列表中，已验证） | 【实测】 |
| hooks 能否切换当前线程模型 | **不能**。文档未提供任何改变当前模型的 hook 输出；`PreModelRequest`/`PostModelRequest` 仅作诊断。hooks 可阻止工具调用、附加上下文、改写 PreToolUse 输入、在 Stop 时续跑 | 【文档】hooks 页 |
| hooks 能否观测用量 | `PostModelRequest` 输入含 `token_usage`、`model`、`agent_type`（本版本二进制中存在该事件）。本项目提供可选的用量 hook | 【文档】hooks 页；【实测】版本含该事件；字段形状【未验证】 |
| App Server 的模型切换边界 | `turn/start` 可带 `model` / `effort` 覆盖，覆盖值成为该线程后续回合的默认；即切换发生在**回合边界**，不能在一个回合中途换模型 | 【文档】app-server 页 |
| 外部客户端能否接管 Desktop 正在运行的线程 | 文档未说明。"能 resume 某个 thread" 不等于能安全接管 Desktop 正在运行的 thread；本项目不这样做，也不碰 Desktop 的私有数据库 | 【文档】未覆盖；设计上回避 |
| 订阅额度读取 | `codex app-server` 的 `account/rateLimits/read` 返回计划内各窗口的已用百分比、窗口长度、重置时间，不调用模型 | 【文档】app-server 页；【实测】 |
| `codex exec` 复用订阅登录 | 是。专家命令在本机以 ChatGPT 登录发出请求，被"用量已达上限"拒绝（说明认证与请求链路通） | 【实测】 |

## 3. 路线选择

**A. 原生自定义子 agent + skill。** 能做到"专家用不同模型"，Desktop 里可以看到子 agent 线程。缺点：
预算、失败计数、循环限制只能写在提示里，没有程序约束；子 agent 的 token 用量服务端拿不到；
子 agent 自己还能继续派生 agent。

**B. 本地 MCP 辅助服务（本项目主体）。** `relay` 服务负责状态、预算、交接文件、用量记录，并在程序层面
拒绝超预算、重复进行中、专家递归升级等情况。专家有两种后端：

- `exec`（默认）：服务端运行 `codex exec --json -m <expert_model> -c model_reasoning_effort=<…>`，
  模型和档位由命令行参数固定；从事件流精确取得专家 token；关闭专家会话里的 relay 服务和子 agent 功能
  （防递归）；`--output-schema` 约束专家输出为结构化 JSON。主线程在工具调用返回前处于等待状态，因此同一时间只有一个写入者。
- `native`：服务批准升级并写好交接文件，主线程按返回的参数派生 `relay_expert` 子 agent（`fork_turns: "none"`），
  等它结束后用 `relay_handback` 回填结果。可在 Desktop 界面里看到专家线程，但专家 token 用量不可见。

默认选 `exec` 的理由：模型选择由命令行参数保证（可核实），用量可精确记录，预算有程序约束。
`native` 作为同一状态层下的备选，待实测后比较。

**C. 客户端改造。** 没有必要：A/B 已覆盖需求，修改 Desktop 安装包或私有数据库在每次更新后都可能失效，且无法安全恢复。不采用。

## 4. 主线程模型由谁决定

执行模型就是 Desktop 当前线程本身。Codex 没有让 MCP 服务或 hook 修改当前线程模型的接口（见上表），
所以执行模型由用户在 Desktop 模型选择器中选定（建议 `gpt-6.2-sol`，档位 medium）。`relay_start` 会把
配置中预期的执行模型告诉线程，但**不强制**。若启用用量 hook，报告会按实际模型分列请求数和 token，可以事后核对。

## 5. 未在 Desktop 实测的点（需要模型额度）

1. Desktop 中显式 `$relay` 是否注入 skill 正文（离线渲染器把 `$relay` 当作普通文本，无法验证）。
2. code mode 下从 `functions.exec` 调用一个持续数分钟的 MCP 工具（专家运行期间）是否稳定，`tool_timeout_sec = 3600` 是否生效。
3. Desktop 拉起的 MCP 服务再启动 `codex exec`，在 Windows 沙箱（`elevated`）下是否正常。
4. `native` 后端：`relay_expert` 实际是否以 astra/high 运行（工具说明如此声明，但未运行）。
5. 用量 hook 的 `token_usage` 实际字段。

更新：第 1–3 项已在 2026-12-07 的 Desktop 验收中确认（见 [acceptance-baseline.md](acceptance-baseline.md)）：技能注入、code mode 下约 70 秒的 MCP 调用，以及 Windows 沙箱下的 `codex exec`。第 4、5 项已于 2026-12-10 确认（见 [quota-optimisation.md](quota-optimisation.md) 第 7.4 节）：原生子 agent 以 gpt-6.2-astra / max 运行，用量 hook 的实际字段也已记录。
