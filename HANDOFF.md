# HANDOFF — Codex Relay（2026-12-07）

给下一位审查/协作者。结论先行：**实现与离线验证已完成，真实模型与 Desktop 端到端验证被账号周额度阻塞**，
阻塞解除后按 [docs/validation.md](docs/validation.md) 的步骤做一次最小验证即可。

## 1. 实际环境与版本

| 项 | 值 |
|---|---|
| 开发方式 | Claude Code 运行在安装 Codex Desktop 的同一台 Windows 机器上（非 WSL/容器/远程） |
| 操作系统 | Windows 11 Home 10.0.26100 x64 |
| Codex Desktop | 26.1201.5006.0（MSIX） |
| Desktop 内置 codex | 0.174.0-alpha.17 |
| 独立 Codex CLI（npm） | 0.171.0（与内置版本不同；本项目调用的是 Desktop 内置版本） |
| 登录 | ChatGPT 订阅登录 |
| Python / Git | 3.13 / 2.54 |
| 默认角色 | executor = gpt-6.2-sol / medium；expert = gpt-6.2-astra / high（来自本机模型目录，可在配置中更换） |

## 2. 项目位置

- 仓库：`D:\Orchestrator`（Git，分支 `main`，尚未推送任何远端）
- 私有笔记（**不在仓库内**，含授权不明的静态分析结果和账号信息）：`D:\Orchestrator-private\`

## 3. 修改过的已有文件

| 文件 | 改动 | 恢复 |
|---|---|---|
| `%USERPROFILE%\.codex\config.toml` | 末尾追加 6 行 `[mcp_servers.relay]`，其余未动（已用 diff 确认） | 备份 `config.toml.relay-backup-20261207-082703`；或运行 `scripts\uninstall.ps1` |
| `%USERPROFILE%\.codex\skills\relay\` | 新增（之前不存在） | uninstall 删除 |
| `%USERPROFILE%\.codex\agents\relay_expert.toml` | 新增（之前不存在） | uninstall 删除 |

未改动：`hooks.json`（用量 hook 只提供工具，未安装）、原有 6 个自定义 agent、已停用的 `codex-orchestrate` skill、
`AGENTS.md`、Desktop 安装目录与任何数据库。

## 4. 已完成的功能

- `relay` MCP 服务（stdio，纯标准库）：`relay_start / relay_record / relay_escalate / relay_handback / relay_status / relay_finish`
- 两个可配置角色；升级原因枚举（repeated_failure、wrong_assumption、design_decision、hard_subproblem、explicit_request）
- 第 2 次验证失败建议升级；预算、记录数、专家超时上限；超限即 `stop_and_report`
- 结构化交接文件（目标与验收、约束、已完成、当前代码状态与 diff、命令与结果、失败尝试、阻塞、期望产物）
- 专家 exec 后端：模型/档位由参数固定，patch 可写、决定/诊断只读，禁用递归与子 agent，结构化输出 schema
- native 后端（Desktop 子 agent `relay_expert`）+ `relay_handback`
- 单写者：exec 后端同步阻塞；同一工作区同时只允许一个进行中的升级
- 状态持久化与中断恢复；追加式审计日志；结束报告
- 用量：专家 token（实测）；订阅限额百分比（开始/升级前后/结束）；可选的 PostModelRequest hook 记录执行模型用量
- 额度已满时不启动专家、不扣预算；同模型同档位退化为单模型
- 安装/卸载脚本（备份、校验、失败自动还原）、演示任务与准备脚本

## 5. 实际执行过的验证与结果

- 离线单元/流程测试 17 项全部通过（替身 codex，不调用模型），包括经 MCP stdio 的完整流程。
- 真实 codex：读取订阅限额成功；专家命令行被接受并发出请求，被"已达用量上限"拒绝。
- 离线渲染模型可见提示（`codex debug prompt-input`）：relay 服务已启动并注入说明；`relay_expert` 角色显示为 astra/high 且不可更改；skill 可加载（显式调用模式）。
- 安装/卸载在临时 CODEX_HOME 上往返后 config.toml 逐字节一致；真实安装只追加了预期的 6 行。
- 发现并修复 3 个问题（见 validation.md）。

## 6. 未验证内容

- 任何真实模型调用（执行或专家）。
- Desktop 中 `$relay` 显式调用是否注入 skill；code mode 下长时间 MCP 工具调用；Desktop 拉起的服务在 Windows 沙箱下再启动 `codex exec`。
- native 后端的实际模型；用量 hook 的实际字段。
- 自动升级策略是否有效；额度是否降低（无对照实验，不给比例）。

## 7. 是否在真实 Desktop 流程中成功运行

**否。** 只验证到"配置能够加载"。

## 8. 是否使用现有订阅路径

是。专家通过本机 `codex exec` 使用现有 ChatGPT 登录；无 API Key、无其他付费方案。

## 9. 可取得的用量数据及其局限

| 数据 | 来源 | 性质 |
|---|---|---|
| 专家 input / cached / output / reasoning tokens | `codex exec --json` 的 `turn.completed` | 实测 |
| 专家耗时 | 进程计时 | 实测 |
| 订阅限额已用百分比（各窗口）与重置时间 | `account/rateLimits/read` | 实测，但整数百分比、覆盖账号全部使用，不能归因到单个任务 |
| 执行模型 token | 可选 PostModelRequest hook | 未安装、字段未实测 |

token 不等于订阅额度；没有计算任何节省比例。

## 10. 具体阻塞

开发当天（2026-12-07）账号的 Codex 周额度已用满，`account/rateLimits/read` 显示 2026-12-10 07:54 UTC 重置。
账号里有一次可用的"重置"机会；是否使用由账号所有者决定，本次开发没有使用。

## 11. 下一步最有价值的工作

1. 额度恢复后，按 validation.md 在 Desktop 跑一次最小验证（一次人为触发的升级），逐级记录结果。
2. 根据实测确认/修正：code mode 中长调用的稳定性、Windows 沙箱下的子进程、skill 注入方式。
3. 安装用量 hook，取得执行模型的真实 token，才能开始讨论成本。
4. 设计一个小规模对照（同一任务：全次旗舰 / relay / 全旗舰各一次），在额度允许时再做；在此之前不宣称节省。
5. 许可证已定为 MIT，提交沿用所有者开发邮箱；发布前再跑一遍 [docs/release-checklist.md](docs/release-checklist.md) 第 5 节的检查命令。
6. 所有者提出可改用另一个 ChatGPT Plus 账号做实测：在 Desktop 中通过官方登录切换账号后，先用 `account/rateLimits/read` 与模型目录核对该账号可用的模型和额度（不消耗额度），必要时调整 `relay.toml` 角色映射，再做最小验证。
