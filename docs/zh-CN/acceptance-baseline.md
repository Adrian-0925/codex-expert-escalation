# 第一阶段验收基线（2026-12-07）

> 本文译自英文版 [acceptance-baseline.md](../acceptance-baseline.md)，已同步至 2026-12-10。如有出入，以英文版为准。
>
> 本文写于项目改名之前，保留当时的名称。`relay` 服务、`relay_*` 工具和 `$relay` 现分别为 `orchestrator`、`orchestrator_*` 和 `$orchestrator`。

被验收的实现提交：`16e4960`（验收过程中没有修改任何代码）。证据副本：[docs/acceptance/2026-12-07/](../acceptance/2026-12-07/)。

## 各级结果（分别记录，低一级不冒充高一级）

| 级别 | 结果 | 依据 |
|---|---|---|
| 配置正确 | **通过** | `codex mcp list` 显示 relay 已启用；Desktop 自己的 app-server（父进程为 OpenAI.Codex 包内的 ChatGPT.exe）拉起了 `relay_mcp.py` |
| 单元测试 | **通过** | `python -m unittest discover -s tests`：17/17（替身 codex，不调用模型） |
| CLI | 未单独执行 | 本次直接做 Desktop 实测，没有走 CLI 辅助路径，节省额度 |
| 认证/计费路径 | **符合** | ChatGPT 订阅登录（Plus），无 API Key；专家通过 Desktop 内置 `codex exec` 使用同一登录 |
| **Desktop 实际接入** | **通过** | 见下方受控任务 |
| 专家调用、上下文交接、任务续接 | **通过**（人为触发的一次升级） | 见下方受控任务 |
| 自动升级策略有效 | 未验证 | 本次升级是人为指定（explicit_request），只证明链路 |
| 额度降低 | 未验证 | 没有对照实验，不给节省比例 |

## 受控任务（Desktop 26.1201.5006.0，内置 codex 0.174.0-alpha.17）

- 工作区：`D:\relay-demo-run`（`scripts/prepare_demo.ps1` 生成，限制最多 1 次升级）。在 Desktop 中新建项目并信任该文件夹（经所有者同意）。
- 线程设置：GPT-6.2 Sol / medium；通过技能补全插入 `$relay`，发送 [validation.md](validation.md) 中的提示词。
- 任务 `20261207-085642-5951`，耗时 4 分 4 秒，结果 completed。

| 环节 | 证据 |
|---|---|
| skill 注入 | 输入 `$rel` 后补全列出 Relay 技能（显式调用模式），插入后执行模型按 SKILL.md 流程调用 relay 工具 |
| code mode 下的 MCP 调用 | Desktop 会话日志：工具以 `tools.mcp__relay__relay_*` 形式在 `exec` 中调用；约 70 秒的 `relay_escalate` 正常返回（执行模型用 `wait` 等待） |
| 执行模型自己完成的部分 | `word_count`、`display_width`（目标测试 2/2 通过并记录）；之后新增 `textstats/__main__.py` |
| 升级与交接 | E1：explicit_request / patch；交接文件 8 节齐全（[E1-handoff.md](../acceptance/2026-12-07/E1-handoff.md)） |
| 专家运行 | Desktop 拉起的 MCP 服务在 Windows 沙箱下成功启动 `codex exec`；65 秒，status=solved，只改了 `textstats/__init__.py` 中的 `wrap()`（[E1-last-message.json](../acceptance/2026-12-07/E1-last-message.json)） |
| 单写者 | 执行模型的补丁记录中没有任何对 `wrap` 的编辑；只在升级前改 `word_count`/`display_width`，交回后新增 `__main__.py` |
| 续接 | 按 handback 运行 `python -m unittest`：9/9 通过并记录；CLI `python -m textstats "the quick brown fox" 10` 输出 `Words: 4` / `the quick` / `brown fox` |
| 结束 | `relay_finish` 生成 [REPORT.md](../acceptance/2026-12-07/REPORT.md)；`.relay/active` 已删除 |
| 复核（本机重新运行） | `python -m unittest` 9/9 OK；CLI 输出同上；`git diff --stat`：`textstats/__init__.py` +42/-4，新增 `textstats/__main__.py` |

## 模型与用量（实测来源与局限）

| 角色 | 模型 | token | 来源 |
|---|---|---|---|
| 执行（Desktop 线程） | gpt-6.2-sol / medium | 24 次请求；input 850,627（cached 817,408），output 3,113 | Desktop 会话日志的 `turn_context` 与逐请求 `token_usage_record`（只读查看） |
| 专家 | 请求的是 gpt-6.2-astra / high；**实际服务端模型：未知** | 1 次运行；input 99,736（cached 74,496），output 812（reasoning 33） | `codex exec --json` 事件；事件流不含模型名 |
| Desktop 审批审查（非 relay） | codex-auto-review / low | 12 轮；input 199,778（cached 165,248），output 803 | Desktop 的 guardian 子会话日志；由线程审批模式「帮我批准」触发 |

- 订阅限额（整个账号，整数百分比）：5 小时窗口 1% → 8%，周窗口 31% → 32%。包含上表三者及同时段其他使用，不能单独归因。
- token 不等于订阅额度；不计算节省比例。

## 观察到的问题（均不阻塞，未修改代码）

1. 专家模型身份无法从 `codex exec --json` 确认，只能记"请求值"。
2. REPORT.md 认为执行模型 token 只能靠 hook 取得；实际 Desktop 会话日志里已有逐请求的模型和 token。是否让 relay 读取它，留到后续决定。
3. Desktop 审批模式「帮我批准」会额外运行审查模型，本次它的输入 token 是专家的约 2 倍。做成本比较时必须固定审批模式。
4. 专家 shell 输出中的中文在事件日志里是乱码（控制台编码问题），不影响文件内容和测试结果。
5. 专家写入的文件是 LF 行尾，演示仓库的 git 提示会转换成 CRLF，属于外观问题。

## 本次对环境的改动

- Codex Desktop：新增项目 `relay-demo-run` 并信任 `D:\relay-demo-run`（经所有者同意）。
- `D:\relay-demo-run`：任务产生的代码改动和 `.relay/` 状态；该目录只是演示用，可以删除。
- 没有改动 `config.toml`、`hooks.json`、Desktop 安装目录或任何数据库。
