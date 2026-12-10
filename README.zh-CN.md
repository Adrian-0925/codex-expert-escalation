# Codex Expert Escalation

[English](README.md) | **简体中文**

[![tests](https://github.com/Adrian-0925/codex-expert-escalation/actions/workflows/tests.yml/badge.svg)](https://github.com/Adrian-0925/codex-expert-escalation/actions/workflows/tests.yml)

**一个 Codex 插件：日常模型干活，遇到难点自动交给更强的模型；同时精简测试输出，少花额度。**

- **难点交给专家**：任务一直由你选的日常模型（例如 GPT-6.2 Sol）来做，只把真正难的那一小块（反复修不好的 bug、要拍板的设计、棘手的函数）交给更强的专家模型（例如 GPT-6.2 Astra / max）。专家做完交回，原线程接着做，不重做已完成的部分。
- **省额度**：测试通过包装命令运行，每个失败完整保留，通过的测试只留计数。同一个失败反复出现会被标出来，提醒换思路或找专家。小改动走轻量模式，不额外调用插件。
- **装上即用**：在 Codex「设置 → Plugins」里一个开关，开着就自动生效，不用每次手动调用。

> 原名 Codex Orchestrator（再早叫 Codex Relay）。插件 id `orchestrator@codex-orchestrator`、`$orchestrator`、`orchestrator_*` 工具名都没变，已有的安装和配置照常可用。

设计参考了 Google Antigravity Orchestrator 公开描述的"规划/执行交接"机制（见 [docs/zh-CN/research-antigravity.md](docs/zh-CN/research-antigravity.md)），
按 Codex Desktop 现有的扩展点（skill + 本地 MCP 服务 + 自定义 agent）独立实现，与 OpenAI、Google 无关联。

> 状态：核心流程（自动启用、找专家、交回继续、包装命令、轻量模式）已在 Codex Desktop 里用真实模型实测过，记录见 [docs/zh-CN/validation.md](docs/zh-CN/validation.md) 和 [docs/zh-CN/quota-optimisation.md](docs/zh-CN/quota-optimisation.md)。
> 能省多少额度**没有可靠的比例数字**：对照样本很少，额度只显示整数百分比。

版本历史见 [CHANGELOG.md](CHANGELOG.md)（英文）。

## 工作方式

```
Codex Desktop 线程（执行模型，例如 gpt-6.2-sol）
  │  $orchestrator 激活 skill → orchestrator_start 记录目标/验收条件/约束/计划
  │  自己写代码、跑测试，orchestrator_record 记录每次验证
  │  同一步骤验证失败第 2 次 / 计划假设不成立 / 需要拍板的设计 / 明确难点
  ▼
orchestrator_escalate ── 生成结构化交接文件（8 节 + 当前 diff + 命令记录）
  │               检查预算、防递归、单写者
  ▼
专家（例如 gpt-6.2-astra/max，`codex exec` 独立进程，同一工作区）
  │  只解决这一个子问题：直接打补丁或给出决定/诊断，并跑验证
  ▼
结构化结果（status、改动、验证、handback.next_steps / verify_commands / replan_if）
  │
  ▼
执行模型从 handback 继续，不重做专家已完成的部分 → orchestrator_finish 生成报告与用量
```

- **单写者**：exec 后端下，主线程在工具调用返回前处于等待状态，专家是唯一写入者。
- **有上限**：每任务升级次数、每步失败次数、记录条数、专家超时都有上限，到上限就停下来向你报告，不会循环。
- **可恢复**：状态写在项目的 `.relay/` 下，每次变更原子写入；中断后 `orchestrator_status` / `orchestrator_start` 自动续上。
- **沿用订阅**：专家通过本机 `codex exec` 运行，使用你已有的 ChatGPT 登录；不需要 API Key，也不调用其他厂商。

## 环境要求

- Codex Desktop 或 CLI。Windows Desktop 已在 26.1201.5006.0 / 内置 codex 0.174.0-alpha.17 上检查过配置加载。
- 已用 ChatGPT 账号登录 Codex。
- Python 3.11+（只用标准库）和 Git。Windows 安装脚本从 PATH 调用 `python`，macOS 和 Linux 安装脚本调用 `python3`。

## 安装（Codex 插件）

Orchestrator 以 **Codex 插件**的形式安装：仓库根目录本身就是插件（`.codex-plugin/plugin.json`），同时也是只含这一个插件的插件源（`.agents/plugins/marketplace.json`，名为 `codex-orchestrator`）。插件会带上 orchestrator MCP 服务和 `$orchestrator` skill，安装后在 Codex「设置 → Plugins」里有一个 **Codex Expert Escalation** 开关。

### Windows

```powershell
powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\install.ps1
```

脚本会：

1. 备份 `%USERPROFILE%\.codex\config.toml` 为 `config.toml.relay-backup-<时间>`。
2. 如果发现旧版的直接注册（`[mcp_servers.relay]` 表或 `%USERPROFILE%\.codex\skills\relay`），先删掉（同样先备份），避免重复加载。
3. 通过 Codex 自带的本地接口（`codex app-server` 的 `marketplace/add`、`plugin/install`）把本目录添加为插件源，并安装 `orchestrator` 插件。配置里只会多出 `[marketplaces.codex-orchestrator]` 和 `[plugins."orchestrator@codex-orchestrator"]` 两项。Codex 会把本目录复制到 `%USERPROFILE%\.codex\plugins\cache\codex-orchestrator\orchestrator\<版本>`；**更新本目录后要重新运行一次脚本**，复制件才会更新。
4. 若不存在则生成设置文件 `%USERPROFILE%\.codex\orchestrator\orchestrator.toml`：有改名前的 `relay.toml`（`%USERPROFILE%\.codex\relay\` 或本目录 `config\`）就沿用它，否则用示例。设置放在插件目录之外，插件更新时不会丢失。
5. 加 `-WithNativeAgent` 时，复制 `agents\orchestrator_expert.toml` 到 `%USERPROFILE%\.codex\agents\`（native 后端和 skill 的后备路径使用）。
6. 在开始菜单和桌面创建 **Codex Expert Escalation** 快捷方式（控制面板，见下文），并删掉旧名字的快捷方式；加 `-NoShortcut` 跳过创建。

先核对设置文件里的模型名（`codex debug models` 或 Desktop 模型选择器里能看到的名字），然后**完全退出并重新打开 Codex Desktop**（「文件 → 退出」）。

也可以不用脚本，在 Codex 里手动安装：「设置 → Plugins → Add」添加插件源（本目录，或 `https://github.com/Adrian-0925/codex-expert-escalation.git`（原地址 `codex-relay` 会自动跳转）），然后安装 Codex Expert Escalation。这样不会创建设置文件和快捷方式，专家模型按内置默认值。从 GitHub 地址安装已实测（2026-12-07，在一个临时的 Codex 配置目录里）：通过 Codex 的 `marketplace/add` 和 `plugin/install` 接口添加上面的 git 地址后，插件源名为 `codex-orchestrator`，装上 `orchestrator@codex-orchestrator` 0.3.0，插件服务加载 6 个工具。Desktop 设置里「Add」按钮本身还没有逐步点过。

旧的直接注册方式（不经过插件系统，只追加 `[mcp_servers.orchestrator]` 并复制 skill）还保留，加 `-Direct` 使用。

**从旧名字升级：** 0.2.0 及以前叫 Codex Relay（插件 `relay@codex-relay`、`$relay`、`relay_*` 工具）。直接重新运行 `install.ps1` 即可：它会卸载旧插件和旧插件源、删掉旧的直接注册和「Codex Relay」快捷方式，把旧的 `relay_expert` agent 换成 `orchestrator_expert`（旧文件改名为 `.bak-<时间>` 保留），并把旧设置复制到新位置。代码包名（`relay/`）和项目里的记录目录（`.relay/`）没有改名，旧任务记录照常可以续做。

### macOS / Linux

这两个平台仅纳入 GitHub Actions 离线测试，尚未用真实 Codex 验证安装和运行。

将 `python3`（3.11+）和 `codex` 加入 PATH，并先启动一次 Codex 生成配置。macOS 在 PATH 找不到 `codex` 时，也会检查内置 CLI。 [OpenAI 文档中的 macOS CLI 路径](https://learn.chatgpt.com/docs/reference/troubleshooting)

- 安装时在仓库根目录运行 `bash scripts/install.sh`。
- 卸载时在仓库根目录运行 `bash scripts/uninstall.sh`。

两个脚本都支持 `--dry-run` 预览，安装时可加 `--with-native-agent` 装上可选的原生专家 agent。脚本使用 `CODEX_HOME` 指定的目录（默认 `~/.codex`），修改前会先备份 `config.toml`。本地插件源记录 Python 的绝对路径以启动 MCP 服务。更新仓库或 Python 路径变动后，重新运行安装脚本，再重启 Codex。控制面板和快捷方式由 Windows 安装脚本提供。

## 从 Codex Desktop 发起

**插件开着就是 orchestrator 模式（0.4.0 起）。** 不用输入 `$orchestrator`：

1. 在 Desktop 打开你的项目，模型选择器里选执行模型（默认配置假设是 `gpt-6.2-sol`，档位 medium）。
2. 直接写任务，例如：`修复 parser 在空输入时崩溃的问题，验收：python -m pytest tests/test_parser.py 全部通过`。
   只要任务会改代码或文件，线程就按 orchestrator 方式做，并会说一声"正在用 orchestrator 模式"；纯提问、解释、不改东西的审查不会启用。
3. 线程会先调用 `orchestrator_start`（有进行中的任务就续上），之后自行工作；需要专家时调用 `orchestrator_escalate`（这一步会等待专家完成，期间不要在该工作区手动改文件）。
4. 结束时线程会调用 `orchestrator_finish`，并在回复里给出专家处理了哪些部分、验证结果和用量。

- 想在某个对话里不用它：直接说"这次不用 orchestrator"。想全部停用：关掉插件开关（见下节）。
- 输入 `$orchestrator` 仍然有效，可以在模型没自动启用时手动指定。
- 中断后在同一项目里接着说"继续"，会从 `.relay/` 里的记录接着做。

实现方式：skill 设为允许自动调用（`allow_implicit_invocation: true`），描述写成"改代码或文件的任务默认使用"；MCP 服务的说明开头写明"默认开启"。Codex 只给模型看服务说明的前约 250 个字符，所以这条规则放在最前面（用 `codex debug prompt-input` 离线渲染确认过，模型能看到这两处）。**模型是否每次都会自动启用，由模型自己判断，还没有用真实任务验证过。**

## 开关

**推荐：Codex 自带的插件开关。** 开 = orchestrator 模式自动生效，关 = Codex 恢复原样。「设置 → Integrations → Plugins」里的 **Codex Expert Escalation** 开关**即时生效**，不用重启。已在 Desktop 26.1201.5006.0 上实测：关掉后右上角提示插件已停用（"... plugin disabled"），新对话里输入 `$` 补全里就没有它了；打开后提示 "enabled"，`$orchestrator` 立刻回到补全里。它写的就是 `config.toml` 里的 `[plugins."orchestrator@codex-orchestrator"] enabled`。

**工具免确认（可选）。** Desktop 新建的 Work 对话输入框旁没有审批模式（Ask for approval / Approve for me / Full access）选择，每次调用 orchestrator 工具都会弹 "Allow once"，弹窗里最多只能选"本对话允许"。要让所有对话都不再弹，运行：

```powershell
python -m relay.settings auto-approve on
```

它只改本插件自己的 MCP 服务：`[plugins."orchestrator@codex-orchestrator".mcp_servers.orchestrator] default_tools_approval_mode = "approve"`（`off` 改回 Codex 默认的 `auto`），命令执行、文件修改和其他插件的审批不受影响，重启 Desktop 后生效。注意：打开后 `orchestrator_escalate` 启动专家（消耗订阅额度）也不再询问；专家不比当前线程强时本来就会跳过。

## 专家模型与重启（控制面板）

双击桌面或开始菜单里的 **Codex Expert Escalation**，会打开一个小窗口，不用输入任何命令：

- **开启 / 关闭 Orchestrator**：一个按钮，和插件开关改的是同一项。点完会问是否马上重启 Codex。
  - 关闭后 Codex 不再加载 orchestrator 服务，`$orchestrator` 也会从补全列表里消失。开启后恢复。
  - 生效时机：面板是 Codex 之外的进程，正在运行的 Codex Desktop 不会读到它写入的改动，所以要重启 Codex 才生效（关闭和开启两个方向都实测过）。想即时生效就用上面的插件开关。
- **重启 Codex**：点了以后，请在 Codex 里选「文件 → 退出」（英文界面是 File → Quit）。只关窗口不算退出，Codex 会留在托盘里。面板等到 Codex 退出后会自动重新打开它，最多等 3 分钟。面板不会强制结束 Codex，以免打断它正在写入的数据。
- **专家模型**：下拉框里是你的账号当前可用的模型，列表读取自 Codex 自带的模型目录，不调用模型。选好档位后点「保存」，之后新开始的 orchestrator 任务就会用新的专家模型，不用重启。

执行模型不在面板里设置。它就是 Codex 对话右下角模型选择器里选的模型，在 Codex 里直接换，Desktop 会记住你的选择。实测发现，新对话默认用哪个模型由 Desktop 自己记录，不由 `config.toml` 里的 `model` 决定，所以面板不去改它。

说明：

- 面板改 Codex 配置时，用的是 Codex 自带的本地接口（`codex app-server` 的 `config/batchWrite`，旧的直接注册方式还会用 `skills/config/write`），和 Desktop 保存自己的设置用的是同一个写入器。只改 orchestrator 自己的那一项。
- 专家模型写在 `%USERPROFILE%\.codex\orchestrator\orchestrator.toml`，在插件目录之外，不进 Git。如果装了 native 专家 agent，它的模型也会一起更新。
- 如果某个项目里有 `.relay\relay.toml`，它会在那个项目里覆盖面板的专家设置。
- Codex 的模型选择器里加不了「Orchestrator」这样的选项：列表来自当前模型提供方（本机只有内置的 `openai`，不可编辑）的模型目录。自定义提供方只能是「网关地址 + API Key」或 AWS Bedrock，要么得转发登录凭证，要么得走 API Key，都违背本项目的边界，所以不做。

## 配置（`%USERPROFILE%\.codex\orchestrator\orchestrator.toml`，或项目内 `.relay\relay.toml`，或环境变量 `RELAY_CONFIG`）

查找顺序：`RELAY_CONFIG` → 项目内 `.relay\relay.toml` → `%USERPROFILE%\.codex\orchestrator\orchestrator.toml` → 改名前的 `%USERPROFILE%\.codex\relay\relay.toml` → 更早的 `config\relay.toml`（旧文件仍会读取，安装脚本或面板第一次保存时会复制到新位置）。旧文件里的 `mcp_server_name = "relay"`、`native_agent_type = "relay_expert"` 读取时会自动换成新名字。

| 段 | 键 | 默认 | 说明 |
|---|---|---|---|
| roles | executor_model / executor_reasoning_effort | gpt-6.2-sol / medium | 执行模型就是 Desktop 线程本身，此处仅用于告知和报告，不强制 |
| roles | expert_model / expert_reasoning_effort | gpt-6.2-astra / max | 专家模型，由命令行参数固定 |
| roles | model_order | ["gpt-6.2-sol", "gpt-6.2-astra"] | 从弱到强；线程和专家用不同模型时据此判断谁更强 |
| expert | require_stronger_than_thread | true | 专家不比当前线程强时跳过升级（见下） |
| expert | escalation_mode | eager | 什么时候找专家：`eager` 积极，`balanced` 先自己做（见下） |
| budget | max_escalations_per_task | 2 | 用完后返回 stop_and_report |
| budget | max_failed_verifications_per_step | 2 | balanced 模式下第 2 次失败建议升级（与 Antigravity 公开的"失败两次"一致）；eager 模式第 1 次就建议 |
| budget | max_records_per_task / expert_timeout_sec | 200 / 1200 | 防失控 |
| expert | backend | exec | `exec` 或 `native`（Desktop 子 agent） |
| expert | codex_command | auto | 自动找 Desktop 内置的最新 codex.exe，其次 PATH |
| usage | read_rate_limits | true | 开始/升级前后/结束时读取订阅限额百分比（不调用模型） |

两个角色配成同一模型同一档位时，升级直接返回 `single_model`，即单模型运行。

**什么时候找专家（`escalation_mode`）。** 默认 `eager`，即积极找专家。实测发现，只说"只能靠猜时再升级"，能力强的执行模型会把难的部分（例如只用标准库算 Unicode 终端列宽）自己做完，从不升级。所以 eager 模式下：

- `orchestrator_start` 会提醒线程：写代码前先看每一步有没有难点，有的话（或拿不准时）先把这一块交给专家，不要先自己试。难点包括：细节多的算法和边界情况（文本与 Unicode、日期时区、浮点、解析）、并发、安全与鉴权、别人依赖的数据格式或公开接口、性能、不熟悉的库或协议，以及用户没定的方案选择。
- 第 1 次验证失败，`orchestrator_record` 就建议升级；只有一眼能看出的小错（拼写、漏导入、路径）才让线程自己改。
- 只把难的核心交给专家，不把整个功能交出去。线程先把难点拆成单独一步，只请专家写最小的那块（例如一个签名给定的辅助函数，或一个方案决定），并在 `notes` 里写明其余部分自己来写。普通循环、接线、参数、输入输出、格式、报错信息、测试和验证都由线程做。交给专家的说明里也要求它只做核心、验证适可而止（几个有针对性的用例，不做穷举）。实测原因：第一版把整个 `wrap_text` 交给了专家，专家还穷举核对了两万多组输入，一次用掉约 31% 的 5 小时额度。
- 日常的修改、接线、写测试和跑验证仍由线程自己做；每个任务最多升级 `max_escalations_per_task` 次。

改成 `balanced` 就恢复先自己做、失败两次再升级。无论哪种模式，"不会降级升级"的规则都优先：线程不比专家弱时不会升级。eager 会多用专家额度。

**不会"降级升级"。** 开始任务和每次升级前，服务器读取当前线程实际在用的模型和推理档位，再和专家比较。来源：Codex 每次调用工具时附带的 `_meta["x-codex-turn-metadata"]` 里的 `model` / `reasoning_effort`（Codex Desktop 26.1201 实测，Work 线程也有）；没有时再用 `codex app-server` 的只读 `thread/read` 按线程 id 查本地线程（Desktop 的 Work 线程不在本地线程库里，查不到）。比较规则：

- 同一模型：专家档位必须更高才升级（例如线程是 gpt-6.2-astra / max、专家是 gpt-6.2-astra / xhigh 或 max，就不升级）。
- 不同模型：按 `model_order` 排位，专家排位更高才升级。
- 读不到或无法比较（`unknown`）：照常允许升级，并在回复里说明原因。

不升级时返回 `skipped_not_stronger`，不启动专家，也不占预算；`orchestrator_start` 的回复里 `expert_check` 会提前说明。

**省钱的专家配置。** 专家不一定要用旗舰模型。如果平时大多是简单任务、偶尔才有难点，又嫌旗舰太贵，可以让专家用同一个日常模型、只调高思考强度，并限制单个任务最多花多少：

```toml
[roles]
expert_model = "gpt-6.2-sol"          # 和线程同一个模型……
expert_reasoning_effort = "xhigh"     # ……但想得更深（线程用 medium）

[budget]
max_escalations_per_task = 1          # 每个任务最多调用一次专家
expert_timeout_sec = 600              # 专家最多跑 10 分钟
```

在控制面板里选模型和强度再点保存，效果一样。受"不往下升级"规则约束，只有专家比线程强时才会调用：专家设为 sol / xhigh 时，sol / medium 或 high 的线程会升级，sol / xhigh 或 max 的线程不会。

## 记录与用量

每个任务在项目的 `.relay/tasks/<task_id>/` 下：`state.json`（完整状态）、`handoffs/E*-handoff.md`（交接文件）、
`experts/E*-events.jsonl`（专家事件流）、`REPORT.md`（结束报告）；`.relay/ledger.jsonl` 是追加式审计日志。
`.relay/` 自带 `.gitignore`，不会进你的项目提交。

用量的含义与局限：

- 专家 token（input / cached / output / reasoning）来自 `codex exec --json` 事件流，属于实测值。
- 执行模型（Desktop 线程）的 token：从该线程自己的本机会话日志只读读取（`~/.codex/sessions/.../rollout-*-<线程id>.jsonl`），只算任务时间窗口内的部分；云端线程没有本机日志，显示 unknown。失败或重试的模型请求不在日志里，要信任可选的用量 hook（`python scripts\hooks_tool.py add`）才有：装了之后，凡是有 `.relay` 目录的项目（包括轻量模式、没开任务的线程）每个请求记一行状态和用量，观察结果按线程和时间窗口列出各状态的请求数，日志超过 5 MB 自动轮换。
- 订阅限额只有百分比，覆盖账号在该窗口内的全部使用，粒度粗；token 数不等于订阅额度；本项目不计算节省比例。

## 额度优化（0.5.0，第一版）

不换模型、不降推理强度、不改验收要求，只减少无关输出、重复读取和无效重试。详细设计、Desktop 实测数据和"哪些已验证、哪些是候选"见 [docs/zh-CN/quota-optimisation.md](docs/zh-CN/quota-optimisation.md)。

- **观察**：`orchestrator_observe`，以及 `orchestrator_finish` 报告里的"Observation"一节。只读解析线程的会话日志，字节、估算 token、实际 token、账户额度百分比分开列，拿不到的写 unknown。会单独列出升级期间执行线程自己的请求和轮询。
- **跑测试的包装命令**：`orchestrator_start` 返回 `run_wrapper`，例如 `python -X utf8 <插件目录>\orchestrator_run.py --step <步骤> -- python -m unittest -v`。命令完整执行，原始日志存到 `.relay/runs/<run_id>/`；每个失败和错误完整显示，其余输出原样显示，只省掉通过的测试行和进度点。认不出的格式、解析失败、日志存不下时原样透传。用 `orchestrator_runs` 搜索或展开原始日志。
- **失败记录**：同一个失败测试始终是同一个编号。区分"代码没改就重跑""改了代码但失败一样""换了策略""有新证据"，同一个修复连续两次失败得一模一样，就标为卡住，建议诊断、换策略或升级。只是重跑没改过的代码，只能说明失败能稳定复现：这时只建议自己诊断，不建议升级，这种重跑也不算验证失败。`--repeat N` 一次连跑 N 遍，指出哪些失败每次都有、哪些是偶发。不会自动标记成功。审查发现用 `orchestrator_issue`，重复报告返回原编号。
- **配置与上下文审计**：`orchestrator_audit`（或 `python -m relay.audit <项目目录>`）。只读检查：速度档位、指令文件大小和是否超限、实际注入的内容、技能描述总量、重复、可能冲突的规则、过时引用、本插件注入内容是否变了。
- **项目文档索引**：`orchestrator_index`。给项目 Markdown 文档建"标题 → 行号"索引，按文件哈希自动失效重建，线程只读需要的几行。
- **切换成本**：`scripts/routing_cost.py` 统计会话日志。实测中途换模型或推理强度后，下一次请求的缓存命中中位数只有约 10%（不换时约 99.5%），所以线程开始时就选定模型和强度，难点交给专家，主线程不换。
- **轻量模式**（默认开）：日常修改和修 bug（哪怕一开始还不知道原因）不开任务账本，只用包装命令跑测试，省掉开始和结束两次调用；新写的代码落在难点领域（解析、文本与 Unicode、日期时区等）、改动到三个文件以上、同一个修复连续两次失败，或用户点名要专家时，才转到完整流程。`orchestrator.toml` 里 `[workflow] light_small_tasks = false` 可关掉。
- 适配器：Python `unittest`、pytest（`pytest` 或 `python -m pytest`）、Playwright Test（`playwright test`）、Jest（`jest`）和 Vitest（`vitest run`）。JavaScript 测试也支持通过 `npm`/`pnpm`/`yarn` 脚本运行。其他命令原样透传。
- **自动改用包装命令的 hook**（可选，默认不装）：`python scripts\hooks_tool.py add rewrite`，然后在 Codex 里信任它。线程自己敲的测试命令会被改成走包装命令：脚本前面设置环境变量、输出编码等语句原样保留，只改最后一条测试命令（后面跟一句 `exit $LASTEXITCODE` 也可以）。复合写法（管道、`&&`、重定向、here-string 等）原样放行，hook 出错也放行。注意：Codex 要求改写命令时同时给出 `permissionDecision: "allow"`，所以被改写的测试命令可能不再弹审批（沙箱照常生效）。`python scripts\hooks_tool.py remove rewrite` 移除。

## 已知限制

- 执行模型由 Desktop 模型选择器决定，Codex 没有让 MCP 或 hook 改当前线程模型的接口。
- 是否升级主要靠 skill 指令与 `orchestrator_record` 的失败计数；"自动识别难点"的效果没有验证过。
- 专家看到的是交接文件 + 当前 diff，不是完整会话历史（Codex 中完整历史分叉无法换模型，且成本高）。
- exec 后端的专家运行期间，Desktop 只显示一个进行中的工具调用，看不到专家的逐步过程（过程在 `E*-events.jsonl`）。
- 没有像 Antigravity 那样按固定节奏强制交回审查。
- 以上 Desktop 相关行为尚待真实运行验证，清单见 [docs/zh-CN/codex-integration.md](docs/zh-CN/codex-integration.md) 第 5 节。

## 升级兼容性

- 不修改 Desktop 安装目录、缓存或私有数据库；成果都在本仓库和你的项目 `.relay/` 下。
- codex 可执行文件路径在每次调用时重新解析，Desktop 更新换了 `bin\<hash>` 目录也不受影响。
- 插件复制件由 Codex 自己通过 `plugin/install` 写入 `plugins\cache`，本项目不直接改那个目录。
- 依赖的外部接口：`codex exec` 参数（`--json`、`-m`、`-c`、`-s`、`--output-schema`、`-o`、`--ephemeral`）、`codex app-server` 的 `account/rateLimits/read`、`config/batchWrite`、`marketplace/add|remove`、`plugin/install|uninstall`、插件清单格式（`.codex-plugin/plugin.json`、`.agents/plugins/marketplace.json`、`.mcp.json`）、MCP stdio、skill 目录格式、自定义 agent TOML。专家进程用 `-c plugins.orchestrator@codex-orchestrator.enabled=false` 关掉插件（这个键必须不加引号，加了引号 Codex 不认，已实测）。Codex 更新后先跑：

  ```powershell
  python -m unittest discover -s D:\Orchestrator\tests
  ```

  再按 [docs/zh-CN/validation.md](docs/zh-CN/validation.md) 做一次最小验证。GitHub Actions 会在 Windows（Python 3.11 和 3.13）、Ubuntu 和 macOS（Python 3.13）上运行离线测试。

## 卸载与恢复

```powershell
powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\uninstall.ps1
```

先备份 `config.toml`，再通过 Codex 的接口卸载插件（`plugin/uninstall`，Codex 会删掉自己的插件复制件）并移除 `codex-orchestrator` 插件源；本目录不动。旧版直接注册的 `[mcp_servers.relay]` 表和 skill 复制件如果还在，也一并删除。最后删掉 orchestrator_expert agent 和两个快捷方式。`%USERPROFILE%\.codex\relay\` 里的设置和项目里的 `.relay/` 记录保留，需要的话手动删除。
只想临时停用的话，用插件开关就够了，不用卸载。
若装了可选 hook：`python D:\Orchestrator\scripts\hooks_tool.py remove all`。
需要精确回到安装前的文件，可把最新的 `config.toml.relay-backup-<时间>` 复制回 `config.toml`（会丢掉之后对该文件的其他改动）。

## 许可证与声明

MIT，见 [LICENSE](LICENSE)。运行时不含第三方代码，仅用 Python 标准库；来源与排除项见 [docs/zh-CN/release-checklist.md](docs/zh-CN/release-checklist.md)。

本项目是独立的个人项目，与 OpenAI、Google 无关联，也未获其认可。Codex、ChatGPT、Antigravity、Gemini 及模型名称归各自所有者，此处仅作描述性使用。

## 目录

```
relay/              MCP 服务与编排逻辑（仅标准库；代码包名沿用 relay）
  tools.py          orchestrator_start / record / escalate / handback / status / finish
  expert.py         exec 后端：运行 codex exec 并解析事件
  handoff.py        交接文件（8 节）
  templates/, schemas/  专家协议与输出 schema
  usage_hook.py     可选 PostModelRequest 用量 hook
  rewrite_hook.py   可选 PreToolUse hook：测试命令自动走包装命令
  unittest_adapter.py, playwright_adapter.py  输出适配器
orchestrator_mcp.py        MCP 入口
.codex-plugin/      插件清单 plugin.json（名称、版本、skill 与 MCP 入口、显示信息）
.agents/plugins/    插件源清单 marketplace.json（codex-orchestrator，只含 orchestrator 一个插件）
.mcp.json           插件的 MCP 服务定义（python ./orchestrator_mcp.py）
assets/orchestrator.svg  插件图标（本项目自绘）
skill/orchestrator/ Desktop 中的 $orchestrator skill
agents/             orchestrator_expert 自定义 agent（native 后端 / 后备）
config/             配置示例
scripts/            安装、卸载、演示准备、hook 管理
examples/demo-task/ 最小验证用的小任务
tests/              离线测试（替身 codex，不调用模型）
.github/workflows/  GitHub Actions：每次推送跑离线测试
docs/               调研、接入、验证、发布清单（英文；中文原文在 docs/zh-CN/）
HANDOFF.md          交接说明（英文；中文原文 HANDOFF.zh-CN.md）
CHANGELOG.md        版本历史（英文）
```
