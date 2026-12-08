---
name: easy-skills-manager
description: Use when creating, installing, updating, listing, auditing, repairing, syncing, or diagnosing user-level Agent Skills across Codex, Claude Code, Gemini, Antigravity/T3, OpenCode, and Qoder. Manage registry packages and links without modifying MCP settings.
metadata:
  version: "2.2.0"
---

# Easy Skills Manager

管理用户级 skill 的创建、安装、审计、结构修复、同步和对账。公共仓库 `~/.easy-skills/registry/` 只存直接实体子包；各端通过直接 symlink 使用它们。默认只读或 dry-run，不调用其他 Agent、不改 MCP、不扫描项目父目录。

## 先判断任务

| 用户意图 | 第一条命令或动作 |
| --- | --- |
| 公共仓库/技能仓库「装了什么」 | `python3 scripts/manage_registry.py list`，不要以各端目录代替账本 |
| 各端 / 跨端状态 | `python3 scripts/detect_agents.py --markdown` |
| 单包详情、链接健康 | `python3 scripts/manage_registry.py info NAME --json` |
| 漏记、断链、来源不同、迁移引用或中断现场 | `python3 scripts/manage_registry.py doctor [NAME] --json`，不自动修复 |
| 创建 / 改造 | 先走当前 Agent 原生 creator，再按下述规则归一化 |
| 审计 / 结构修复 | 先 validate；获得修复授权后才 repair |
| 安装 / 更新 / 同步 | 先预览来源、受影响端点及配置文件，再按用户选择 `--apply` |

没有明确给出包路径时，先找当前目录的 `SKILL.md`，再找公共仓库同名直接子包；均不匹配就询问，不猜目录。包名必须是 1–64 位 ASCII 小写字母、数字组成的单词，以单个连字符分隔。

## 创建、审计与修复

1. 先用当前端的原生创建能力或规范，见[原生 creator 路由](references/native-creator-routing.md)。不要启动其他 Agent 代写。
2. 按[跨端归一化规则](references/portability-rules.md)整理 `SKILL.md`、引用、脚本、模板及 `AGENTS.md`、`CLAUDE.md`、`GEMINI.md`、`agents/openai.yaml`。只创建实际需要的资源，避免嵌套 `SKILL.md`。
3. 执行 `python3 scripts/validate_skill_package.py PATH --json`。报告 `pass` / `warning` / `fail`、兼容问题及需要授权的修复；警告不阻断安装。
4. 经明确确认才执行 `python3 scripts/repair_skill_package.py PATH --apply`。仅补结构，不改业务目标、触发语义或正文。
5. 创建、修复或验收完毕后，询问是否安装、不同步/同步所有可用端/选择端点；不要把创建或开发授权当作部署授权。

## 安装与更新

```sh
python3 scripts/install_skill.py /path/to/my-skill --agents all
python3 scripts/install_skill.py owner/repo --subdir packages/my-skill --agents qoder --apply
python3 scripts/install_skill.py generator --source-type script --script /path/to/generator --apply
python3 scripts/manage_registry.py update my-skill --apply
```

本地包仍须同名。GitHub 接受简写或完整 GitHub URL，可用仓内相对 `--subdir` 精确指定包并供更新复用。脚本只在 `--apply` 时执行，通过 `$SKILL_OUTPUT_DIR`、`$SKILL_AGENT` 传参，必须产生一个包。不在 dry-run 中执行脚本、克隆或分配临时目录；名称和校验若待获取，明确标为待定。脚本来源、未知来源、仓库自引用或更新改名不自动替换；要求用户提供可信的外部来源。

安装保留包内有效相对链接，过滤运行元数据和缓存。更新已有实体包使用同卷原子交换，不支持时保留旧包并报错。既有 v1 账本首次实际写回前，锁内保存原始字节到 `~/.easy-skills/manifest.v1.original.yaml`。

## 选择同步端点

具体 ID、准入证据和路径见[端点矩阵](references/agent-matrix.md)。同步前先探测，再展示范围：

```sh
python3 scripts/detect_agents.py --markdown
python3 scripts/sync_to_agents.py /path/to/my-skill --agents all
python3 scripts/manage_registry.py sync my-skill --agents antigravity-t3 --apply
python3 scripts/manage_registry.py unsync my-skill --agents codex --apply
python3 scripts/manage_registry.py remove my-skill --apply
```

- `all`：AGY 选可用的 `~/.gemini/config/skills`，不可用时回退已准入的旧目录；在两种情况下，都加全部已发现 T3 profile 的原生目标。旧 `antigravity`、`antigravity-cli` 和新 `antigravity-global` 可单选；`antigravity-t3` 聚合，`antigravity-t3@<完整 ID>` 精确选择。同一物理目标只操作一次。
- OpenCode 只管 `~/.config/opencode/skills`。CLI 与配置父目录均存在时，`all` / `opencode` 的 `--apply` 自动建缺失的 skills，不代写 `~/.claude/skills` 或 `~/.agents/skills`。正向同步会检查 `OPENCODE_DISABLE_CLAUDE_CODE_SKILLS` 和 `OPENCODE_DISABLE_CLAUDE_CODE`：`1` 或不区分大小写的 `true` 为已启用；保留显式未启用值。未配置时只向当前 zsh 的 `~/.zshrc` 或 bash 的 `~/.bashrc` 幂等追加 `export OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1` 标记块；告知实际文件路径，并提示：**请新开终端，并从新环境重启 OpenCode 应用后生效**。未知 shell、链接或不可写的 profile、残缺标记仅告警并给手动命令。
- `linked` 与 `unchanged` 都记账，未选中仍有效的链接保留。仅显式选择**一个具体 ID** 并 `--apply` 才能备份接管外部链接或实体；`all`、多选、集合只跳过并告警。解除时只动直接受管链接。主配置与 profile 的迁移插件目录只读；引用 registry 时拦截整次删除。
- 外部路径通过独立同步入口时自动安装，仍只提交一次。Qoder 使用 `${QODER_CONFIG_DIR:-~/.qoder}/skills`，管理同一端点时保持覆盖一致，可用 `/skills reload` 刷新。

## 巡检、回退与报告

`doctor` 合并实体包、账本和已知端点，逐项列 code、包、位置、端点、期望和实际值。本地来源摘要忽略 mtime 及安装过滤项；脚本和远端只报 `not_comparable`。命令支持前置或后置 `--json`；成功或仅提示退出 0，确定异常/部分失败退出 1，参数用法错误退出 2。

```sh
python3 scripts/manage_registry.py --json list
python3 scripts/manage_registry.py doctor my-skill --json
python3 scripts/sync_to_agents.py ~/.easy-skills/registry/my-skill --agents qoder --restore
python3 scripts/sync_to_agents.py ~/.easy-skills/registry/my-skill --agents qoder --restore --apply
```

归档默认在 `~/.cache/easy-skills-manager/backups/`，按 `registry` / `agent` 和物理目标区分。恢复仅用于仍是原受管链接的端点，漂移时保留现场。旧 `pre-symlink-*` 按原路径哈希兼容，`pre-install-*` 无身份，须人工归属。中断时先用 doctor 查看 `pending-transaction.json` 中的操作和暂存路径；后续写操作会停止，不自动重放或清理现场。解除、删除、恢复和只读巡检均不修改 shell profile。

交付时报告实际路径、验证结论、授权同步范围、逐端结果、未处理的警告与回退方式。
