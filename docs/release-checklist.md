# 公开发布前清单

## 1. 第三方内容清单

| 内容 | 位置 | 来源 | 许可证 | 处理 |
|---|---|---|---|---|
| 第三方代码 | — | 无 | — | 运行时只用 Python 标准库；没有复制、改写或打包任何第三方代码 |
| 第三方依赖 | — | 无 | — | 无 `requirements`；测试也只用标准库 `unittest` |
| Antigravity 公开文档 | docs/research-antigravity.md | antigravity.google/docs | Google 网站条款 | 只做转述与链接，无整段引用 |
| Antigravity Python SDK | 同上（引用路径与符号名） | github.com/google-antigravity/antigravity-sdk-python @97c5c53d | Apache-2.0 | 只阅读，未复制代码；仅提及文件路径与 proto 字段名 |
| Antigravity CLI CHANGELOG | 同上 | github.com/google-antigravity/antigravity-cli @c639628e | **仓库未附许可证** | 只引用版本号与事实，不复制原文 |
| Codex 文档 | docs/codex-integration.md | learn.chatgpt.com/docs | OpenAI 网站条款 | 转述与链接 |
| Codex 行为事实 | docs/codex-integration.md | 本机 `codex debug prompt-input`、`--help`、`mcp list` 输出 | Codex CLI 为 Apache-2.0；输出中的提示文字属 OpenAI | 只陈述事实，不收录提示原文 |
| 模型名称（gpt-6.2-sol 等） | 配置示例、文档 | 本机模型目录 | 商标/名称，非代码 | 作为可替换的配置值出现 |
| Codex 插件清单格式（字段名与目录约定） | .codex-plugin/plugin.json、.agents/plugins/marketplace.json、.mcp.json | 参照本机已装插件的清单字段：text-to-cad（github.com/earthtojake/text-to-cad，MIT）和 Codex 自带插件源；以及 `codex app-server generate-json-schema` 生成的接口 schema | 字段名属格式约定，不是受保护的表达 | 只沿用字段名和结构，所有取值（描述、提示、颜色等）为本项目自写；未复制对方的文件、图标或文案 |
| 插件图标 | assets/orchestrator.svg | 本项目自绘 | MIT（随本项目） | — |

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
| 本项目代码与文档 | MIT（[LICENSE](../LICENSE)，Copyright (c) 2026 Adrian Oswald） |
| 依赖 | 无 |

## 4. 授权/发布事项

已决定（2026-12-07，所有者确认）：

- 许可证：MIT。
- 提交身份：沿用所有者的开发邮箱（本机全局 Git 配置），同意随历史公开。
- 在 README 中加入"与 OpenAI、Google 无关联"的声明。
- 公开发布：2026-12-07 创建公开仓库 https://github.com/Adrian-0925/codex-relay 并推送 `main`（发布前已按第 5 节检查工作区与全部历史）。

仍需留意：

1. **Antigravity CLI 仓库无许可证。** 本项目只引用其 CHANGELOG 中的事实（版本号、功能描述的转述），一般不构成复制；如需更保守，可删去对该仓库的具体版本条目，只保留官方文档来源。
2. **OpenAI / Google 名称与模型名。** 只作描述性使用；README 未使用其商标作为项目名或标识，并已声明无关联。
3. **测试用演示任务**（examples/demo-task）为本项目原创。

## 5. 发布前检查命令

```powershell
git -C D:\Orchestrator grep -n -I -E "38966|prolite|accountId|RateLimitResetCredit|@gmail" -- .
git -C D:\Orchestrator log --format="%an <%ae>" | Sort-Object -Unique
python -m unittest discover -s D:\Orchestrator\tests
```

第一条应无输出；第二条确认提交身份是你想公开的那个。
