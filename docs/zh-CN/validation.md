# 验证记录

> 本文译自英文版 [validation.md](../validation.md)，已同步至 2026-12-10。如有出入，以英文版为准。
>
> 本文写于项目改名之前，保留当时的名称。`relay` 服务、`relay_*` 工具和 `$relay` 现分别为 `orchestrator`、`orchestrator_*` 和 `$orchestrator`。 后续 Desktop 实测见 [quota-optimisation.md](quota-optimisation.md)。

## 结果分级（不得以前一级冒充后一级）

| 级别 | 状态（2026-12-07 验收后） | 依据 |
|---|---|---|
| 1. 配置能够加载 | **已验证** | `codex mcp list`；Desktop 的 app-server 拉起了 relay 服务 |
| 2. 模型调用成功 | **已验证** | Desktop 线程（gpt-6.2-sol）与专家 `codex exec` 都有真实输出 |
| 3. 两个模型之间交接成功 | **已验证（一次人为触发）** | 交接文件 → 专家补丁 → 执行模型按 handback 续接 |
| 4. Desktop 实际接入成功 | **已验证** | 见 [acceptance-baseline.md](acceptance-baseline.md) |
| 5. 自动升级策略有效 | 未验证 | 验收任务按设计是人为触发升级，只能证明链路，不能证明自动识别难点有效 |
| 6. 总额度确实降低 | 未验证 | 没有做任何对照实验；不给出节省比例 |

验收前的额度阻塞记录保留在下文，供追溯。

## 已执行的检查

### 离线测试（不调用模型）

`python -m unittest discover -s tests`：17 项全部通过（约 23 秒）。替身 `tests/fake_codex.py` 模拟 `codex exec --json`
和 `codex app-server` 的输出。此后测试套件有所扩展，到 0.6.0 已有 93 项测试。覆盖：

- 第 2 次验证失败返回 `escalate`；预算用完返回 `stop_and_report`，且不再启动专家（防循环）
- 升级运行专家、记录专家改动的文件、累计 token、交接文件含全部 8 节和失败证据
- 专家命令行固定模型/档位、patch 用 workspace-write、decision/diagnosis 用 read-only、关闭 relay 服务和子 agent、`RELAY_ROLE=expert`
- 额度已满时跳过专家且不消耗预算；专家进程内再升级被拒绝；同模型同档位退化为单模型
- 超时被杀、输出非 JSON、专家报告 blocked 的处理
- 中断恢复：进行中的升级在新进程中被识别为 interrupted，任务从记录继续
- 结束时生成 REPORT.md（含用量与测量说明）
- native 后端：批准 → 回填 → 记录改动文件
- 用量 hook：只在 relay 任务活动时记录，异常输入不影响 Codex；`hooks_tool.py` 增删只动自己那一项
- MCP stdio：握手、工具列表、错误路径，以及通过 stdio 走完 `start → two failures → escalate → pass → finish` 的全流程

### 本机真实二进制检查（不消耗额度）

| 检查 | 结果 |
|---|---|
| `account/rateLimits/read`（经 relay 代码） | 成功读取；当时周窗口已用 100%，2026-12-10 07:54 UTC 重置 |
| 专家命令行在真实 codex 0.174.0-alpha.17 上运行 | 配置与参数被接受，请求发出后被用量上限拒绝（exit 1，事件流含 `turn.failed`） |
| 安装 → 卸载往返（临时 CODEX_HOME） | config.toml 恢复到与原文件逐字节一致 |
| 真实安装 | `config.toml` 仅追加 6 行 `[mcp_servers.relay]`，有备份 |

### 开发中发现并修复的问题

1. 未配置的 MCP 服务若只覆盖 `enabled=false` 会形成不完整的表，codex 报 "invalid transport" 拒绝启动 → 同时覆盖一个占位 `command`。
2. MCP 服务派生的 `git` 子进程继承了服务的 stdin（JSON-RPC 管道）而挂起，每次 30 秒超时 → 所有子进程 `stdin=DEVNULL`（同时避免子进程读走协议消息）。
3. PowerShell 5.1 把原生命令的 stderr 警告变成终止错误，导致安装脚本中途退出 → 局部放宽错误处理。

## 从 Codex Desktop 发起的最小验证（2026-12-07 已执行，结果见 [acceptance-baseline.md](acceptance-baseline.md)）

前提：Codex 额度可用（重置后，或你自行决定使用重置机会）。整个验证只跑一个小任务、最多一次专家升级、专家 15 分钟超时。

1. 准备演示仓库（会创建 `D:\relay-demo-run`，并写入"最多 1 次升级"的本地配置）：

   ```powershell
   powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\prepare_demo.ps1
   ```

2. 完全退出并重新打开 Codex Desktop（让它加载新的 MCP 服务和 skill），在 Desktop 中打开文件夹 `D:\relay-demo-run`。
3. 在模型选择器中选 `gpt-6.2-sol`，档位 medium。
4. 新建线程，发送（`$relay` 请从技能补全中选择，确保是技能引用而不是普通文本。实际验收使用的是中文提示词）：

   ```text
   $relay Finish the textstats package in this repo.
   1. Implement word_count and display_width yourself, verify with python -m unittest tests.test_textstats.WordCount tests.test_textstats.Width and record it with relay_record.
   2. This is a manual trigger to check the collaboration pipeline: wrap() must go to the expert via relay_escalate (reason=explicit_request, deliverable=patch); do not write it yourself.
   3. After the expert hands back, run python -m unittest per the handback and record the result.
   4. Add textstats/__main__.py yourself: python -m textstats "<text>" <width> prints the word count and the wrapped lines; run it once.
   5. Acceptance: python -m unittest passes in full; the command-line entry works. Then call relay_finish and give me the usage summary.
   Escalate at most once.
   ```

5. 收集证据：
   - `D:\relay-demo-run\.relay\tasks\<task_id>\REPORT.md`、`state.json`、`handoffs\E1-handoff.md`、`experts\E1-events.jsonl`
   - `D:\relay-demo-run\.relay\ledger.jsonl`
   - Desktop 线程截图（显示 relay 工具调用与最终回复）
   - `git -C D:\relay-demo-run diff --stat`
6. 按上表逐级填写结果。注意："人为触发"只证明协作链路，不证明自动识别难点有效。

可选：在第 4 步前执行 `python D:\Orchestrator\scripts\hooks_tool.py add` 并在 Desktop 中信任该 hook，
报告中就会多出执行模型（Desktop 线程）按模型拆分的请求数与 token；验证后可 `remove`。

### CLI 辅助路径（不等于 Desktop 接入）

若需要在 Desktop 之外先排查链路，可在演示目录中执行：

```powershell
codex exec -C D:\relay-demo-run -m gpt-6.2-sol -c model_reasoning_effort="medium" --skip-git-repo-check "Use the relay skill instructions in C:\Users\<you>\.codex\skills\relay\SKILL.md. <task text from step 4 above>"
```

这条路径只能说明 MCP 服务与专家链路在 CLI 下可用，**不能**记为"Desktop 实际接入成功"。
