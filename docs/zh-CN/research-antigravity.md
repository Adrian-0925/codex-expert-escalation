# Antigravity Orchestrator 调研记录（仅公开来源）

> 本文译自英文版 [research-antigravity.md](../research-antigravity.md)，已同步至 2026-12-10。如有出入，以英文版为准。
>
> 本文写于项目仍名为 Codex Relay 时。文中的 `relay.toml`、`relay_record` 等现已对应 `orchestrator.toml`、`orchestrator_*`。

调研日期：2026-12-07。本文件只引用公开文档、公开仓库和许可证明确的源码；引用均为转述，不复制原文。

## 证据等级

| 标记 | 含义 |
|---|---|
| 【文档】 | 官方公开文档 |
| 【源码】 | 公开源码（注明 commit 与路径） |
| 【发行说明】 | 公开仓库中的 CHANGELOG（仅作事实引用） |
| 【实测】 | 本机实际运行得到 |
| 【推断】 | 根据上面材料做出的推断，未经运行验证 |
| 【未验证】 | 假设，尚无证据 |

## 来源

| 编号 | 来源 | 版本 / 时间 | 许可与使用方式 |
|---|---|---|---|
| D1 | https://antigravity.google/docs/models/ （"Choose a model"，含 Orchestrator 小节） | 2026-12-07 读取 | 官方文档，转述引用 |
| D2 | https://antigravity.google/docs/cli/headless/ | 2026-12-07 读取 | 官方文档，转述引用 |
| S1 | github.com/google-antigravity/antigravity-sdk-python | commit `97c5c53d`（2026-11-18），SDK 0.1.24 | Apache-2.0，只阅读，不复制代码 |
| C1 | github.com/google-antigravity/antigravity-cli `CHANGELOG.md` | commit `c639628e`（2026-12-05） | 仓库未附许可证，只引用事实，不复制文字 |

**范围说明。** 我们还对公开 wheel 中的编译二进制做过一次有边界的静态字符串检查。它附带的 Apache-2.0 声明是否覆盖从中提取的文字，目前无法确认，所以那部分结果**没有放进本仓库**，也没有用于实现：本项目的设计只依据下列公开材料。

## 已确认的公开事实

1. **两个角色，一个会话。** Orchestrator 在一个会话里配对两个模型：规划模型负责探索代码库、写计划、审查进度；执行模型负责搜索、改文件、跑构建和测试。【文档 D1】
2. **不是前置路由器。** 文档说明它不会先给提示词分类再选模型，而是两个模型在同一任务里来回交接控制权，交接发生在一次回复内部。【文档 D1】
3. **每条用户消息都从只读规划开始。** 规划模型消除歧义，写出具体实施计划，计划里包含"出现什么情况应重新规划"的条件。对简单问题直接回答；对已经谈妥步骤的小追问，很快给出简短计划。【文档 D1】
4. **重新规划的触发条件**（文档列出的）：某个验证步骤失败两次、遇到与预期不符的接口、出现计划没定下来的设计选择。此时控制权交回规划模型，由它查看会话状态并修补计划。【文档 D1】
5. **进度审查。** 执行模型向规划模型报告进度，规划模型据此收尾、继续剩余步骤或更新计划。【文档 D1】
6. **同模型退化。** 两个角色选同一模型、同一思考档位时，直接单模型运行，不做交接。CLI 发行说明 1.5.17 进一步说明：同一模型族的不同思考档位仍然走两阶段的 plan-and-execute。【文档 D1，发行说明 C1】
7. **配置面。** 桌面端在设置里分别指定规划模型和执行模型；CLI 1.5.14 起在 `/model` 中分别选 Planner / Executor 及各自思考档位，并保存到 `settings.json` 的 `orchestrator` 项；1.5.15 起两者默认档位为 high。【文档 D1，发行说明 C1】
8. **CLI 1.5.10** 为企业账号加入 Orchestrator：由一个模型规划，再把计划的执行交给另一个模型。1.5.22 修复了在 Orchestrator（发行说明称 "plan-and-execute"）会话中调用 `run_workflow` 的问题，说明该模式在 CLI 本地会话中运行。【发行说明 C1】
9. **结构化输出（headless）。** `--output-format json|stream-json`；stream-json 事件有 `init`、`step_update`、`result`；`result` 含 `usage`（input / output / thinking / cache_read / total tokens）；派生子 agent 的步骤带 `subagent_info`。文档**没有**给出每一步由哪个模型产生的字段，也没说明 Orchestrator 的交接在事件流中如何体现。【文档 D2】
10. **SDK 与运行时的关系。** Python SDK 本身不含 planner / orchestrator 逻辑（全仓库检索 `orchestrat|planner|replan|handoff` 无相关实现），会话由 SDK 通过 protobuf 驱动一个随 wheel 分发的已编译 `localharness` 二进制完成（`google/antigravity/connections/local/local_connection.py` 中的 `_get_default_binary_path_external`）。【源码 S1】
11. **通用预算与停止原因（SDK 层，非 Orchestrator 专属）。** `localharness.proto` 定义了 `BudgetConfig`（`max_model_calls`、`max_tool_calls`、输入/输出/总 token 上限、作用域）、`TrajectoryStateUpdate.StopReason`（各类超限、`QUOTA_EXHAUSTED`）、`SubagentsConfig.max_nesting_depth`（默认 1）、`CustomAgent.model`（每个自定义 agent 可单独指定模型）。【源码 S1】这些是 SDK 通用机制，**不能**据此认定 Orchestrator 使用了它们。【推断】

## 对 8 个问题的回答

| # | 问题 | 结论 | 证据 |
|---|---|---|---|
| 1 | 控制逻辑在本地吗 | CLI 本地会话中运行 plan-and-execute；SDK 源码不含该逻辑，在编译运行时里。具体实现未公开。 | 发行说明 C1；源码 S1；实现细节【未验证】 |
| 2 | 规划产出的结构 | 具体实施计划 + 重新规划条件；小任务短计划，问题直接回答。具体格式未公开。 | 文档 D1 |
| 3 | 执行模型拿到完整历史还是筛选上下文 | 公开资料说两者在同一会话、规划模型"查看会话状态"，指向共享会话历史；是否另有筛选未公开。 | 文档 D1；【推断】 |
| 4 | 谁决定交回旗舰 | 文档只列触发条件（验证失败两次等）并称交接自动发生；是模型主动请求还是程序规则，未公开。 | 文档 D1；机制【未验证】 |
| 5 | 交接时如何保存成果、失败证据、未解决问题 | 未公开。同一会话意味着历史本身即记录。 | 【推断】 |
| 6 | 旗舰完成什么后交回 | 写出（修补后的）计划后交给执行模型；审查后收尾、继续或改计划。 | 文档 D1 |
| 7 | 重试上限 / 预算 / 终止 / 单模型退化 | 只公开了"验证失败两次"；同模型同档位直接单模型。无公开的阶段预算或升级次数上限。 | 文档 D1、发行说明 C1 |
| 8 | 哪些可迁移 | 见下节 | — |

**停止深挖的理由。** 剩下的未知项（触发机制的内部实现、审查节奏的具体数值、内部提示词）即使弄清，也改变不了 Codex 侧的技术选择：Codex Desktop 没有可替换主线程模型的扩展点，我们只能在"子任务交给另一个模型"这一层实现，而这一层所需的行为规则，公开资料已经足够定义。

## 迁移到 Codex 的映射

| Antigravity 机制 | 能否迁移 | Codex Relay 中的对应 |
|---|---|---|
| 两个角色可分别配置模型与档位 | 能 | `relay.toml` 的 `[roles]`：`executor_model` / `expert_model` 及各自 effort |
| 强模型每条消息先规划，弱模型执行 | **有意改变** | 用户的目标是常规工作留在次旗舰、旗舰只处理难点，所以默认由执行模型（Desktop 主线程）直接干活，旗舰按需介入。若需要"先规划"，可在开始时以 `design_decision` 升级一次，让专家给出 `decision`。 |
| 计划附"何时重新规划"的条件 | 能 | 专家结果的 `handback.replan_if`；执行模型遇到这些迹象就再次升级而不是自行发挥 |
| 验证失败两次即交回 | 能 | `relay_record` 按步骤计数，第 2 次失败返回 `action: escalate`（`max_failed_verifications_per_step`，默认 2） |
| 意外接口 / 未定设计 → 交回 | 能（靠指令） | `relay_escalate` 的 `wrong_assumption` / `design_decision` 原因，由 skill 规定使用时机 |
| 执行方报告进度、规划方审查 | 部分 | 升级时由服务端把已记录的命令、结果、diff 汇总进交接文件；没有定时强制审查（见限制） |
| 同模型同档位 → 单模型 | 能 | 两个角色映射到同一模型和档位时，`relay_escalate` 返回 `single_model`，不启动专家 |
| 共享完整会话历史 | **不迁移** | Codex 子线程若完整分叉历史就会继承父模型、不能换模型（见 [codex-integration.md](codex-integration.md)），且成本高。改为结构化交接文件（8 节）+ 当前 diff，专家看到的是筛选后的上下文 |
| 交接在同一回复内自动发生 | 部分 | exec 后端：一次 MCP 工具调用内完成"交出 → 专家 → 交回"，主线程不需要用户介入 |
| 平台额度/BYOK 计费 | 不迁移 | 依赖 Google 账户体系；本项目沿用 ChatGPT 订阅登录 |
| 依赖 Gemini/Claude 具体模型 | 不迁移 | 只保留角色名，模型名由配置给出 |
