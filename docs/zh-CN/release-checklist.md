# 公开发布前清单

> 本文译自英文版 [release-checklist.md](../release-checklist.md)，已同步至 2026-12-10。如有出入，以英文版为准。

## 1. 第三方内容清单

| 内容 | 位置 | 来源 | 许可证 | 处理 |
|---|---|---|---|---|
| 第三方代码 | — | 无 | — | 运行时只用 Python 标准库；没有复制、改写或打包任何第三方代码 |
| 第三方依赖 | — | 无 | — | 无 `requirements`；测试也只用标准库 `unittest` |
| Antigravity 公开文档 | [docs/research-antigravity.md](research-antigravity.md) | antigravity.google/docs | Google 网站条款 | 只做转述与链接，无整段引用 |
| Antigravity Python SDK | 同上（引用路径与符号名） | github.com/google-antigravity/antigravity-sdk-python @97c5c53d | Apache-2.0 | 只阅读，未复制代码；仅提及文件路径与 proto 字段名 |
| Antigravity CLI CHANGELOG | 同上 | github.com/google-antigravity/antigravity-cli @c639628e | **仓库未附许可证** | 只引用版本号与事实，不复制原文 |
| Codex 文档 | [docs/codex-integration.md](codex-integration.md) | learn.chatgpt.com/docs | OpenAI 网站条款 | 转述与链接 |
| Codex 行为事实 | [docs/codex-integration.md](codex-integration.md) | 本机 `codex debug prompt-input`、`--help`、`mcp list` 输出 | Codex CLI 为 Apache-2.0；输出中的提示文字属 OpenAI | 只陈述事实，不收录提示原文 |
| 模型名称（gpt-6.2-sol 等） | 配置示例、文档 | 本机模型目录 | 商标/名称，非代码 | 作为可替换的配置值出现 |
| Codex 插件清单格式（字段名与目录约定） | .codex-plugin/plugin.json、.agents/plugins/marketplace.json、.mcp.json | 参照本机已装插件的清单字段：text-to-cad（github.com/earthtojake/text-to-cad，MIT）和 Codex 自带插件源；以及 `codex app-server generate-json-schema` 生成的接口 schema | 字段名属格式约定，不是受保护的表达 | 只沿用字段名和结构，所有取值（描述、提示、颜色等）为本项目自写；未复制对方的文件、图标或文案 |
| 插件图标 | assets/orchestrator.svg | 本项目自绘 | MIT（随本项目） | — |
| rtk（rtk-ai/rtk）v1.3.0 | [docs/quota-optimisation.md](quota-optimisation.md)（只有设计对比） | github.com/rtk-ai/rtk | 根目录 Apache-2.0；`engine/`（以及 README 所称 `proxy/`）为 BUSL-1.1 | 只读 README 与许可证，未读、未复制任何源码；输出适配器按 Python `unittest` 的文档格式独立实现。借鉴的只是公开的设计原则（只看失败、解析失败就透传原文、不比原输出长） |
| context-mode（mksglu/context-mode）2.0.0-next | 同上 | github.com/mksglu/context-mode | Elastic License 2.0（非开源许可证） | 只读 README 与许可证，未读、未复制源码；原文外置与按需回读为本项目独立实现（按行号读取、子串/正则搜索，无 SQLite/FTS） |
| Codex 会话日志字段名（token_usage_record、thread_settings_applied 等） | relay/observe.py | 本机 Codex Desktop 写出的会话日志（只读） | 格式约定 | 只读取字段名与数值，不复制日志内容；账号与用户 ID 不读取进报告 |
| Python `unittest` 输出格式 | relay/unittest_adapter.py | CPython 文档与标准库实际输出 | PSF（只依据格式，不含其代码） | 正则按格式自写 |

## 2. 刻意排除在仓库之外的材料

| 材料 | 原因 | 存放 |
|---|---|---|
| 从 `google_antigravity` wheel 中编译二进制 `localharness.exe` 提取的字符串与据此做的推断 | wheel 标注 Apache-2.0，但该二进制由非公开源码构建，嵌入的提示文字等是否在许可范围内不明 | 仓库外私有笔记，未进入 Git 历史 |
| 从 Codex Desktop 内置 `codex.exe` 提取的字符串 | 同上（alpha 构建中的内部文字） | 同上 |
| 账号相关信息（计划类型、账号 ID、限额重置凭证等） | 个人信息 | 不写入仓库；代码中只保留计划层面的百分比，主动丢弃账号 ID |

实现与公开文档的关系：交接触发条件（失败两次、计划假设不成立、未定的设计选择）、"重新规划条件"、同模型退化
均来自公开文档 D1；其余（MCP 工具、交接文件结构、预算、状态与恢复、用量记录）为本项目独立设计。

## 3. 许可证清单

| 组件 | 许可证 |
|---|---|
| 本项目代码与文档 | MIT（[LICENSE](../../LICENSE)，Copyright (c) 2026 Adrian Oswald） |
| 依赖 | 无 |

## 4. 授权/发布事项

已决定（2026-12-07，所有者确认）：

- 许可证：MIT。
- 提交身份：沿用所有者的开发邮箱（本机全局 Git 配置），同意随历史公开。
- 在 README 中加入"与 OpenAI、Google 无关联"的声明。
- 公开发布：2026-12-07 创建公开仓库 https://github.com/Adrian-0925/codex-relay 并推送 `main`（发布前已按第 5 节检查工作区与全部历史）。
- 对外名称（2026-12-09，所有者确认）：**Codex Expert Escalation**。名字和简介要让不了解项目的人一眼看懂用途。插件显示名、简介、README 开头、控制面板和快捷方式已改；插件 id `orchestrator@codex-orchestrator`、`$orchestrator`、`orchestrator_*` 工具名、`relay/` 包名和 `.relay/` 目录不改（改了会让已有安装失效，界面上也看不到）。

2026-12-10 已按所有者确认完成下面三步（0.6.0）：仓库已改名为 https://github.com/Adrian-0925/codex-expert-escalation ，简介和 topics 已设置，插件清单和 README 已换成新地址。原步骤保留如下：

1. GitHub 仓库从 `codex-relay` 改名为 `codex-expert-escalation`（GitHub 会把旧地址自动跳转过去）。
2. 仓库简介改为："Codex plugin: your everyday model does the work, hard sub-problems go to a stronger expert model, and long test output is trimmed to save quota."；加 topics，例如 `codex`、`codex-plugin`、`mcp`、`llm`、`developer-tools`。
3. 改名之后，再把 `.codex-plugin/plugin.json` 里的 `homepage`、`repository`、`websiteURL`、`supportURL`，以及 README 里的 git 地址换成新地址，然后推送。

仍需留意：

1. **Antigravity CLI 仓库无许可证。** 本项目只引用其 CHANGELOG 中的事实（版本号、功能描述的转述），一般不构成复制；如需更保守，可删去对该仓库的具体版本条目，只保留官方文档来源。
2. **OpenAI / Google 名称与模型名。** 只作描述性使用；README 未使用其商标作为项目名或标识，并已声明无关联。
3. **测试用演示任务**（examples/demo-task）为本项目原创。

自 2026-12-10 起，主 README 和文档使用英文。原中文文档保存在 [README.zh-CN.md](../../README.zh-CN.md)、[HANDOFF.zh-CN.md](../../HANDOFF.zh-CN.md) 和 [docs/zh-CN/](./)。发布历史见 [CHANGELOG.md](../../CHANGELOG.md)。

## 5. 发布前检查命令

```powershell
git -C D:\Orchestrator grep -n -I -E "38966|prolite|accountId|RateLimitResetCredit|@gmail" -- .
git -C D:\Orchestrator log --format="%an <%ae>" | Sort-Object -Unique
python -m unittest discover -s D:\Orchestrator\tests
```

第一条应无输出；第二条确认提交身份是你想公开的那个。每次推送时，GitHub Actions 也会运行测试（`.github/workflows/tests.yml`）。
