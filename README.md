# Codex Relay

让 Codex Desktop 的一个任务里，**次旗舰模型做常规工作，旗舰模型只处理明确的难点**，处理完再交回次旗舰继续。
设计参考了 Google Antigravity Orchestrator 公开描述的"规划/执行交接"机制（见 [docs/research-antigravity.md](docs/research-antigravity.md)），
按 Codex Desktop 现有的扩展点（skill + 本地 MCP 服务 + 自定义 agent）独立实现。

> 状态：最小原型。离线测试和配置加载已验证；**尚未在 Desktop 里用真实模型跑通**，也**没有测过节省比例**。
> 详见 [docs/validation.md](docs/validation.md)。

## 工作方式

```
Codex Desktop 线程（执行模型，例如 gpt-6.2-sol）
  │  $relay 激活 skill → relay_start 记录目标/验收条件/约束/计划
  │  自己写代码、跑测试，relay_record 记录每次验证
  │  同一步骤验证失败第 2 次 / 计划假设不成立 / 需要拍板的设计 / 明确难点
  ▼
relay_escalate ── 生成结构化交接文件（8 节 + 当前 diff + 命令记录）
  │               检查预算、防递归、单写者
  ▼
专家（例如 gpt-6.2-astra/high，`codex exec` 独立进程，同一工作区）
  │  只解决这一个子问题：直接打补丁或给出决定/诊断，并跑验证
  ▼
结构化结果（status、改动、验证、handback.next_steps / verify_commands / replan_if）
  │
  ▼
执行模型从 handback 继续，不重做专家已完成的部分 → relay_finish 生成报告与用量
```

- **单写者**：exec 后端下，主线程在工具调用返回前处于等待状态，专家是唯一写入者。
- **有上限**：每任务升级次数、每步失败次数、记录条数、专家超时都有上限，到上限就停下来向你报告，不会循环。
- **可恢复**：状态写在项目的 `.relay/` 下，每次变更原子写入；中断后 `relay_status` / `relay_start` 自动续上。
- **沿用订阅**：专家通过本机 `codex exec` 运行，使用你已有的 ChatGPT 登录；不需要 API Key，也不调用其他厂商。

## 环境要求

- Windows 上的 Codex Desktop（已在 26.1201.5006.0 / 内置 codex 0.174.0-alpha.17 上检查过配置加载）。
- 已用 ChatGPT 账号登录 Codex。
- Python 3.11+（只用标准库），Git。

## 安装

```powershell
powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\install.ps1
```

脚本会：

1. 备份 `%USERPROFILE%\.codex\config.toml` 为 `config.toml.relay-backup-<时间>`，然后**只追加**一个 `[mcp_servers.relay]` 表（`tool_timeout_sec = 3600`，因为专家会运行数分钟）；用 `codex mcp list` 校验，Codex 拒绝就自动还原。
2. 把 `skill\relay` 复制到 `%USERPROFILE%\.codex\skills\relay`。
3. 加 `-WithNativeAgent` 时，复制 `agents\relay_expert.toml` 到 `%USERPROFILE%\.codex\agents\`（native 后端和 skill 的后备路径使用）。
4. 若不存在则用示例生成 `config\relay.toml`。
5. 在开始菜单和桌面创建 **Codex Relay** 快捷方式（控制面板，见下节）；加 `-NoShortcut` 跳过。

先核对 `config\relay.toml` 里的模型名（`codex debug models` 或 Desktop 模型选择器里能看到的名字），然后**完全退出并重新打开 Codex Desktop**。

## 从 Codex Desktop 发起

1. 在 Desktop 打开你的项目，模型选择器里选执行模型（默认配置假设是 `gpt-6.2-sol`，档位 medium）。
2. 在输入框输入 `$relay`，从技能补全中选中 Relay，然后写任务，例如：
   `$relay 修复 parser 在空输入时崩溃的问题，验收：python -m pytest tests/test_parser.py 全部通过`
3. 线程会先调用 `relay_start`，之后自行工作；需要专家时调用 `relay_escalate`（这一步会等待专家完成，期间不要在该工作区手动改文件）。
4. 结束时线程会调用 `relay_finish`，并在回复里给出专家处理了哪些部分、验证结果和用量。

中断后在同一项目里再次 `$relay 继续`，会从 `.relay/` 里的记录接着做。

## 开关、专家模型与重启（控制面板）

双击桌面或开始菜单里的 **Codex Relay**，会打开一个小窗口，不用输入任何命令：

- **开启 / 关闭 Relay**：一个按钮。点完会问是否马上重启 Codex。
  - 关闭后 Codex 不再加载 relay 服务，`$relay` 也会从补全列表里消失。开启后恢复。
  - 生效时机：Codex Desktop 只在启动时读取这个设置，所以要重启 Codex 才生效。已在 Desktop 26.1201.5006.0 上实测，关闭和开启两个方向都需要重启。
- **重启 Codex**：点了以后，请在 Codex 里选「文件 → 退出」（英文界面是 File → Quit）。只关窗口不算退出，Codex 会留在托盘里。面板等到 Codex 退出后会自动重新打开它，最多等 3 分钟。面板不会强制结束 Codex，以免打断它正在写入的数据。
- **专家模型**：下拉框里是你的账号当前可用的模型，列表读取自 Codex 自带的模型目录，不调用模型。选好档位后点「保存」，之后新开始的 relay 任务就会用新的专家模型，不用重启。

执行模型不在面板里设置。它就是 Codex 对话右下角模型选择器里选的模型，在 Codex 里直接换，Desktop 会记住你的选择。实测发现，新对话默认用哪个模型由 Desktop 自己记录，不由 `config.toml` 里的 `model` 决定，所以面板不去改它。

说明：

- 开关改 Codex 配置时，用的是 Codex 自带的本地接口（`codex app-server` 的 `config/batchWrite` 和 `skills/config/write`），和 Desktop 保存自己的设置用的是同一个写入器。只改 relay 自己的那两项。
- 专家模型写在 `config\relay.toml`，这个文件不进 Git。如果装了 native 专家 agent，它的模型也会一起更新。
- 如果某个项目里有 `.relay\relay.toml`，它会在那个项目里覆盖面板的专家设置。
- Codex 的模型选择器里加不了「Relay」这样的选项：列表来自 OpenAI 服务器返回的账号模型目录，本地没有官方方式扩展；要绕过它就得拦截登录凭证，本项目不做。

## 配置（`config\relay.toml`，或项目内 `.relay\relay.toml`，或环境变量 `RELAY_CONFIG`）

| 段 | 键 | 默认 | 说明 |
|---|---|---|---|
| roles | executor_model / executor_reasoning_effort | gpt-6.2-sol / medium | 执行模型就是 Desktop 线程本身，此处仅用于告知和报告，不强制 |
| roles | expert_model / expert_reasoning_effort | gpt-6.2-astra / high | 专家模型，由命令行参数固定 |
| budget | max_escalations_per_task | 2 | 用完后返回 stop_and_report |
| budget | max_failed_verifications_per_step | 2 | 第 2 次失败建议升级（与 Antigravity 公开的"失败两次"一致） |
| budget | max_records_per_task / expert_timeout_sec | 200 / 1200 | 防失控 |
| expert | backend | exec | `exec` 或 `native`（Desktop 子 agent） |
| expert | codex_command | auto | 自动找 Desktop 内置的最新 codex.exe，其次 PATH |
| usage | read_rate_limits | true | 开始/升级前后/结束时读取订阅限额百分比（不调用模型） |

两个角色配成同一模型同一档位时，升级直接返回 `single_model`，即单模型运行。

## 记录与用量

每个任务在项目的 `.relay/tasks/<task_id>/` 下：`state.json`（完整状态）、`handoffs/E*-handoff.md`（交接文件）、
`experts/E*-events.jsonl`（专家事件流）、`REPORT.md`（结束报告）；`.relay/ledger.jsonl` 是追加式审计日志。
`.relay/` 自带 `.gitignore`，不会进你的项目提交。

用量的含义与局限：

- 专家 token（input / cached / output / reasoning）来自 `codex exec --json` 事件流，属于实测值。
- 执行模型（Desktop 线程）的 token 默认**测不到**。可选安装用量 hook：`python scripts\hooks_tool.py add`，并在 Codex 中信任它，之后报告会按模型列出请求数与 token。
- 订阅限额只有百分比，覆盖账号在该窗口内的全部使用，粒度粗；token 数不等于订阅额度；本项目不计算节省比例。

## 已知限制

- 执行模型由 Desktop 模型选择器决定，Codex 没有让 MCP 或 hook 改当前线程模型的接口。
- 是否升级主要靠 skill 指令与 `relay_record` 的失败计数；"自动识别难点"的效果没有验证过。
- 专家看到的是交接文件 + 当前 diff，不是完整会话历史（Codex 中完整历史分叉无法换模型，且成本高）。
- exec 后端的专家运行期间，Desktop 只显示一个进行中的工具调用，看不到专家的逐步过程（过程在 `E*-events.jsonl`）。
- 没有像 Antigravity 那样按固定节奏强制交回审查。
- 以上 Desktop 相关行为尚待真实运行验证，清单见 [docs/codex-integration.md](docs/codex-integration.md) 第 5 节。

## 升级兼容性

- 不修改 Desktop 安装目录、缓存或私有数据库；成果都在本仓库和你的项目 `.relay/` 下。
- codex 可执行文件路径在每次调用时重新解析，Desktop 更新换了 `bin\<hash>` 目录也不受影响。
- 依赖的外部接口：`codex exec` 参数（`--json`、`-m`、`-c`、`-s`、`--output-schema`、`-o`、`--ephemeral`）、`codex app-server` 的 `account/rateLimits/read`、MCP stdio、skill 目录格式、自定义 agent TOML。Codex 更新后先跑：

  ```powershell
  python -m unittest discover -s D:\Orchestrator\tests
  ```

  再按 [docs/validation.md](docs/validation.md) 做一次最小验证。

## 卸载与恢复

```powershell
powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\uninstall.ps1
```

删除 `[mcp_servers.relay]` 表（先备份）、relay skill 和 relay_expert agent；项目里的 `.relay/` 记录保留。
若装了用量 hook：`python D:\Orchestrator\scripts\hooks_tool.py remove`。
需要精确回到安装前的文件，可把最新的 `config.toml.relay-backup-<时间>` 复制回 `config.toml`（会丢掉之后对该文件的其他改动）。

## 许可证与声明

MIT，见 [LICENSE](LICENSE)。运行时不含第三方代码，仅用 Python 标准库；来源与排除项见 [docs/release-checklist.md](docs/release-checklist.md)。

本项目是独立的个人项目，与 OpenAI、Google 无关联，也未获其认可。Codex、ChatGPT、Antigravity、Gemini 及模型名称归各自所有者，此处仅作描述性使用。

## 目录

```
relay/              MCP 服务与编排逻辑（仅标准库）
  tools.py          relay_start / record / escalate / handback / status / finish
  expert.py         exec 后端：运行 codex exec 并解析事件
  handoff.py        交接文件（8 节）
  templates/, schemas/  专家协议与输出 schema
  usage_hook.py     可选 PostModelRequest 用量 hook
relay_mcp.py        MCP 入口
skill/relay/        Desktop 中的 $relay skill
agents/             relay_expert 自定义 agent（native 后端 / 后备）
config/             配置示例
scripts/            安装、卸载、演示准备、hook 管理
examples/demo-task/ 最小验证用的小任务
tests/              离线测试（替身 codex，不调用模型）
docs/               调研、接入、验证、发布清单
HANDOFF.md          交接说明
```
