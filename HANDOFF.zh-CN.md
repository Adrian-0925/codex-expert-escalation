# HANDOFF — Codex Expert Escalation（始于 2026-12-07，更新于 2026-12-10）

> 本文译自英文版 [HANDOFF.md](HANDOFF.md)，已同步至 2026-12-10。如有出入，以英文版为准。

> 名称沿革：Codex Relay（≤ 0.2.0）→ Codex Orchestrator（0.3.0，应所有者要求）→ 对外名称 **Codex Expert Escalation**（0.6.0）。插件 `orchestrator@codex-orchestrator`、`$orchestrator`、`orchestrator_*` 工具、`orchestrator_expert` agent、代码包 `relay/` 和项目记录目录 `.relay/` 均沿用原名。GitHub 仓库于 2026-12-10 从 `codex-relay` 改名为 `codex-expert-escalation`。第 5 节及以前的验收记录保留当时的名称。

给下一位审查/协作者。结论先行：**第一阶段已在真实 Codex Desktop 中通过最小验收**（一次人为触发的升级，
执行 → 专家 → 续接 → 结束全链路），基线见 [docs/acceptance-baseline.md](docs/zh-CN/acceptance-baseline.md)。发布历史见 [CHANGELOG.md](CHANGELOG.md)。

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
| 默认角色 | executor = gpt-6.2-sol / medium；expert = gpt-6.2-astra / max（来自本机模型目录，可在配置中更换） |

## 2. 项目位置

- 仓库：`D:\Orchestrator`（Git，分支 `main`）；公开远端 https://github.com/Adrian-0925/codex-expert-escalation （2026-12-07 经所有者同意以 `codex-relay` 为名创建，2026-12-10 改名，旧地址会自动跳转）
- 私有笔记（**不在仓库内**，含授权不明的静态分析结果和账号信息）：`D:\Orchestrator-private\`

## 3. 修改过的已有文件

| 文件 | 改动 | 恢复 |
|---|---|---|
| `%USERPROFILE%\.codex\config.toml` | 现状：只有 `[plugins."orchestrator@codex-orchestrator"]` 和 `[marketplaces.codex-orchestrator]` 两项属于本项目，其余未动（每一步都用 diff 确认）。经过：第一阶段追加 `[mcp_servers.relay]` → 改为插件 `relay@codex-relay` → 改名为现在的插件 | 改名前的备份 `config.toml.orchestrator-backup-20261207-131626`；改插件前 `config.toml.relay-uninstall-backup-20261207-125856`；最初安装前 `config.toml.relay-backup-20261207-082703`；或运行 `scripts\uninstall.ps1` |
| `%USERPROFILE%\.codex\plugins\cache\codex-orchestrator\` | Codex 通过 `plugin/install` 写入的插件复制件（旧的 `codex-relay` 已由 `plugin/uninstall` 删除） | uninstall 删除 |
| `%USERPROFILE%\.codex\orchestrator\orchestrator.toml` | 新增，复制自 `%USERPROFILE%\.codex\relay\relay.toml`（后者是 0.2.0 时从原 `config\relay.toml` 复制的，仍保留） | 手动删除 |
| `%USERPROFILE%\.codex\skills\relay\` | 第一阶段新增；改为插件后已删除（插件自带 skill） | — |
| `%USERPROFILE%\.codex\agents\orchestrator_expert.toml` | 新增；旧的 `relay_expert.toml` 改名为 `relay_expert.toml.bak-20261207-131626` 保留 | uninstall 删除 |
| 开始菜单 / 桌面快捷方式 | 「Codex Orchestrator」（从 0.6.0 起，`install.ps1` 创建的快捷方式名为「Codex Expert Escalation」）。旧的「Codex Relay」快捷方式已删除 | uninstall 删除 |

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
- 打包成 Codex 插件（0.2.0）：仓库根目录即插件和插件源 `codex-relay`；`install.ps1` 默认按插件安装，并迁移旧的直接注册；设置移到 `~/.codex/relay/relay.toml`；专家进程用 `-c plugins.relay@codex-relay.enabled=false` 关掉插件。Desktop 实测：「设置 → Plugins」里出现 Codex Relay，开关即时生效（`$relay` 补全随之出现或消失），插件的 MCP 服务能加载 6 个工具
- 改名为 Codex Orchestrator（0.3.0）：`install.ps1` 自动迁移 0.2.0 的安装（卸载旧插件和插件源、换 agent、换快捷方式、复制设置）；旧设置文件里的旧名字在读取时自动换新。Desktop 实测：重启后 Plugins 里是「Codex Orchestrator · codex-orchestrator」，没有残留的 Codex Relay；`$orch` 补全出现「Orchestrator … From Orchestrator」一条；插件 MCP 服务加载 6 个 `orchestrator_*` 工具。改名后的开关即时生效没有重测（机制不变，0.2.0 时测过）
- 自动模式（0.4.0）：插件开着时，改代码的任务默认走 orchestrator（MCP 服务说明 + skill 描述 + `allow_implicit_invocation`）；`codex debug prompt-input` 确认模型能看到这两段
- 不降级升级（0.4.0）：从工具调用自带的 `x-codex-turn-metadata`（`model`、`reasoning_effort`）读线程实际的模型和推理档位，读不到再用只读 `thread/read`（Desktop 的 Work 线程不在本地线程库，`thread/list` 查不到，已实测）；专家不比线程强时返回 `skipped_not_stronger`，不启动专家、不扣预算。同模型比档位，不同模型按 `roles.model_order`；读不到时照常允许。默认专家改为 gpt-6.2-astra / max。Desktop 实测（线程 gpt-6.2-astra / max）：初版用 `thread/list` 读不到 Work 线程，判为 unknown，仍升级了一次。改用调用元数据后复测（2026-12-08，Chat 和 Work 合并后的新线程，gpt-6.2-astra / max，英文提问）：账本记 `escalation_skipped_not_stronger`，没有 `escalation_started`；线程没有另开子代理代替专家，自己设计了边界用例，6 个测试通过。orchestrator 工具调用没有弹出批准，输入框旁的「Approve for me」也在；回复是中文（来自 `~/.codex/AGENTS.md` 的语言规则）。同日不点名复测（gpt-6.2-sol / medium，普通中文需求，不提 orchestrator 和专家，任务是只用标准库算终端列宽，含组合符、零宽连接 emoji、肤色、国旗）：线程自己按技能调用 `orchestrator_start`、记录 5 条、`orchestrator_finish`，账本完整；一次做对、没有失败验证，所以没有升级（`escalations` 为空，专家用量 0），14 个测试通过，抽查 13 个难例全对。当时 Desktop 线程还未自行升级到专家
- 积极升级（`expert.escalation_mode`，默认 `eager`）：所有者要求尽量用专家。`orchestrator_start` 的 `next` 里列出难点类型，要求有难点或拿不准时先交给专家、不要先自己试；第 1 次验证失败 `orchestrator_record` 就返回 `escalate`（一眼可见的小错除外）。线程不比专家弱、或预算用完时不提示。`balanced` 恢复旧行为。模式记在任务 `state.json` 里，任务中途改配置不影响已开始的任务。已重装到插件缓存。Desktop 实测（2026-12-08，gpt-6.2-sol / medium，普通中文需求，不提专家：只用标准库按显示宽度折行，含中英混排、emoji 序列、组合符、行首禁则、强制换行）：开始 13 秒后线程自己升级（`hard_subproblem`，步骤「实现 Unicode 断行」，deliverable patch）；专家 astra / max 跑了 871 秒，输入 321,968 token（其中缓存 290,944），输出 32,089（推理 26,419），状态 solved，改了 wordtools.py；线程接手补了 7 个测试，21 个测试通过，抽查 7 个难例正确。5 小时额度 51% → 82%（期间几乎全是专家）。线程最后的回复没带 `orchestrator_finish` 的用量行。问题：线程的计划只有「实现 Unicode 断行」「添加测试并验证」两步，把整个函数交给了专家（专家还穷举核对了 23,405 组输入），不符合「难的给专家、简单的自己做」。已改：eager 提示和技能要求只交难的核心（最小的一块，例如一个辅助函数或一个决定），在 `notes` 写明自己做的部分；专家说明（`expert_protocol.md`）要求只做核心、验证适可而止。2026-12-10 复测时（[docs/quota-optimisation.md](docs/zh-CN/quota-optimisation.md) 第 7.3 节），线程只把一个需要决策的问题交给专家（138 秒）

## 5. 实际执行过的验证与结果

- 离线单元/流程测试 17 项全部通过（替身 codex，不调用模型），包括经 MCP stdio 的完整流程。
- 真实 codex：读取订阅限额成功；专家命令行被接受并发出请求，被"已达用量上限"拒绝。
- 离线渲染模型可见提示（`codex debug prompt-input`）：relay 服务已启动并注入说明；`relay_expert` 角色显示为 astra/high 且不可更改；skill 可加载（显式调用模式）。
- 安装/卸载在临时 CODEX_HOME 上往返后 config.toml 逐字节一致；真实安装只追加了预期的 6 行。
- 发现并修复 3 个问题（见 [validation.md](docs/zh-CN/validation.md)）。

## 6. 未验证内容

- 专家实际服务端模型（`codex exec --json` 不报告模型名，只能记请求值）。
- native 后端的实际模型；用量 hook 的实际字段。
- 自动升级策略是否有效；额度是否降低（无对照实验，不给比例）。后续部分结果见第 11 节。

## 7. 是否在真实 Desktop 流程中成功运行

**是（2026-12-07，提交 `16e4960`）。** 一个小任务、一次 explicit_request 升级，专家补丁通过全部 9 项测试，
执行模型按 handback 续接并完成 CLI 入口。当时自动升级策略与额度节省仍未验证。

## 8. 是否使用现有订阅路径

是。专家通过本机 `codex exec` 使用现有 ChatGPT 登录；无 API Key、无其他付费方案。

## 9. 可取得的用量数据及其局限

| 数据 | 来源 | 性质 |
|---|---|---|
| 专家 input / cached / output / reasoning tokens | `codex exec --json` 的 `turn.completed` | 实测 |
| 专家耗时 | 进程计时 | 实测 |
| 订阅限额已用百分比（各窗口）与重置时间 | `account/rateLimits/read` | 实测，但整数百分比、覆盖账号全部使用，不能归因到单个任务 |
| 执行模型 token | Desktop 会话日志的逐请求记录（验收时只读查看，从 0.5.0 起由观察模块自动读取），或可选的 PostModelRequest hook | 会话日志实测可得；hook 未安装 |

token 不等于订阅额度；没有计算任何节省比例。

## 10. 具体阻塞

已解除：改用 Plus 账号后完成验收。注意 Desktop 审批模式「帮我批准」会额外运行审查模型（本次 12 轮），比较成本时需固定审批模式。

## 11. 第一阶段之后的工作与后续事项

### 已完成

1. 第二阶段「保持模型能力的额度优化」第一版（0.5.0，2026-12-08）：观察模块、`unittest` 输出适配器与运行包装、失败和审查问题记录、回放检查脚本。设计、实测数据、已验证事项和候选清单见 [docs/quota-optimisation.md](docs/zh-CN/quota-optimisation.md)。实测发现，专家运行期间执行线程每秒轮询一次 `wait`，14.5 分钟内发出 61 个请求，输入约 302 万 token。技能和工具说明现已要求拉长等待间隔。2026-12-10 复测时，主线程每分钟等一次（138 秒内 4 个请求）。
2. 第 5 项和第 6 项（0.5.1）：`orchestrator_audit` 只读审计，`orchestrator_index` 文档索引（按哈希失效），`scripts/routing_cost.py` 切换成本统计。实测发现，中途换模型或强度后缓存命中率中位数为 10.4%（不换为 99.5%）。方案 B 的最大额外开销是等待时的轮询。结果见 [docs/quota-optimisation.md](docs/zh-CN/quota-optimisation.md) 第 5、6 节。2026-12-09 在 Desktop 实测 0.5.1 时，线程自行用包装命令跑测试，验证自动记录，结束报告含观察数据（见同一文档第 8 节）。失败路径也已实测：问题 I1、I2 新建后，在修复后的运行证据支持下变为 passing。据此加了 `--reproduce`。
3. 第 8 项同条件对照（0.5.3，2026-12-09，见 [docs/quota-optimisation.md](docs/zh-CN/quota-optimisation.md) 第 7 节）：同一起点、同模型档位、同需求，分别开启和关闭插件。0.5.2 时插件自身开销（读技能 11.9 KB、finish 6.6 KB 等）超过包装命令省下的测试输出。0.5.3 精简后，工具输出总量 30 KB，低于关闭插件时的 47 KB，未缓存输入和输出 token 与关闭时持平，但仍多约 3 个模型请求（总输入多约 13 万 token，几乎全命中缓存）。只有一对样本。

   轻量模式（0.5.4）：小改动不开任务，只用包装命令。同一基线再跑一次，请求数 7（与插件关闭时相同），总输入 273,672（关闭时 249,454），测试输出 1.9 KB（关闭时 17.6 KB），耗时 63 秒（关闭时 86 秒）。

   2026-12-10 Desktop 补测（见同一文档第 7.3 节）：重复失败陷阱没难住线程（第一次就找到根因，当时重复失败判断仍只在本机验证）。发现轻量模式会绕过积极升级（难点清单在只有完整流程才读的 escalation.md 中），于是把清单放进每轮可见的 MCP 说明和工具描述。修正后，parse_duration 走完整流程，把一个需要决策的问题交给专家。专家运行 138 秒，主线程每分钟等一次，结果 19/19 正确（轻量模式那次为 18/19）。两组日常小任务的插件开关对照差别在波动范围内。
4. Desktop 验收已确认：code mode 中约 70 秒的 MCP 调用、Windows 沙箱下的 `codex exec`、`$relay` 技能注入。
5. 许可证定为 MIT，提交沿用所有者开发邮箱。每次发布前执行 [docs/release-checklist.md](docs/zh-CN/release-checklist.md) 第 5 节的检查。
6. 0.5.x 还加入了 Playwright Test 适配器、可选的 `PreToolUse` 改写 hook 和 `PostModelRequest` 用量 hook（两者都需要在 Codex 中信任），以及控制面板开关。
7. 0.6.0（2026-12-10）：对外名称定为 Codex Expert Escalation，仓库改名为 `codex-expert-escalation`，发布 v0.6.0。同日，主 README 和文档改用英文（原中文文档保存在 README.zh-CN.md、HANDOFF.zh-CN.md 和 docs/zh-CN/），GitHub Actions 在 Windows 上用 Python 3.11 和 3.13 运行离线测试，并加入 CHANGELOG.md。
8. 0.6.1（2026-12-10）：修复第二轮 Desktop 测试发现的问题，包括修 bug 时使用轻量模式、`--repeat`、单纯重跑不升级，以及专家使用包装命令。也修复了首批 CI 运行发现的问题：字节码被计为代码改动、Python 3.11 出现「Ran 0 tests ... OK」、不到 0.05 秒的专家运行未计数，以及一个测试辅助函数吞掉断言失败。已发布 v0.6.1。
9. 0.6.2（2026-12-10）：加入 pytest 输出适配器（包括 pytest 9 的原生子测试报告），在分支上用 Codex（gpt-6.2-sol / high）实现，并用真实的 pytest 9.2 输出核对。用 `scripts/bench_exec.py` 和测试样例 `examples/bench-shipping` 做了无界面基准测试（见 [docs/quota-optimisation.md](docs/zh-CN/quota-optimisation.md) 第 7.6 节）。README 新增成本更低的专家配置示例，`tests/test_meta.py` 防止测试辅助函数覆盖 `unittest.TestCase` 的成员。已发布 v0.6.2。
10. 0.6.3（2026-12-10）：Jest 和 Vitest 适配器，以及 macOS/Linux 支持（install.sh、codex 查找、POSIX 相关修复，CI 覆盖 Windows、Ubuntu 和 macOS）。两项分别由 Codex（gpt-6.2-sol）在各自分支上并行完成，审查后合并；中文文档重新同步；长输出对照（docs/quota-optimisation.md 第 7.7 节）。构建命令的适配器不做了：它们的输出几乎全是错误信息，没有可折叠的内容。

### 尚未完成

2026-12-10 在 Desktop 完成第二轮测试（[docs/quota-optimisation.md](docs/zh-CN/quota-optimisation.md) 第 7.4 节）：增加了插件开关对照样本，走通 `stuck` 全链路，在信任后验证了两个 hook，验证了原生后端（子 agent 以 gpt-6.2-astra / max 运行），并第二次确认线程会自行升级且只把最难的部分交给专家。这轮发现的问题已在 0.6.1 中修改（2026-12-10 发布 v0.6.1），同日于 Desktop 确认修复（见同一文档第 7.5 节）。

1. 0.6.0 中，涉及两个文件的 bug 修复跑了 2 次，两次都没用轻量模式。完整流程约多 3 个请求。现在，MCP 说明、工具描述和技能也将轻量模式设为修 bug 的默认模式。
2. 要求「检查是否偶发失败」会让线程绕过包装命令，循环直接运行测试（有一次产生了 49 KB 测试输出）。现在可以用 `--repeat N`。
3. 在积极模式下，即便是简单 bug，`stuck` 也会触发升级（一行修复的额度增量为 +8%）。现在重跑未改动的代码只会提示「可复现，请诊断」。尝试修复后出现同样的失败两次，才会判为 `stuck`。
4. 原生专家子 agent 跑测试会绕过包装命令。现在专家协议和原生 agent 指令都明确要求使用包装命令。

仍待解决：

1. 量化节省幅度：已在两种输出规模上做无界面对照，每种条件各 3 次（[docs/quota-optimisation.md](docs/zh-CN/quota-optimisation.md) 第 7.6、7.7 节）。包装命令把测试输出减少了 82%（42 KB）和 94%（161 KB），但都没能证明省了 token：Codex 似乎会在模型看到之前截短很长的命令输出，所以关插件时模型也没有为完整输出付费。只有在别的任务类型（失败信息埋在输出中间、多次重跑）可能出现差别时才值得再测。
2. `same_failure` 分类在 Desktop 里还没出现过（只在离线测试里验证过；需要线程的修复以同样方式失败两次，没法强行触发）。
3. macOS 和 Linux：CI 上的离线测试已覆盖；在这两个系统上用真实 Codex 安装和使用插件还没验证。
