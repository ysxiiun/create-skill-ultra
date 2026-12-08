# 用户级端点矩阵 · 2.2.0

所有 skill 均是带 `SKILL.md` 的目录。`detect_agents.py --json` 返回逻辑 ID、逻辑与物理路径、角色、CLI/标记证据、数量、准入原因和 OpenCode profile 状态；`--markdown` 便于阅读。JSON 仍是列表，`agent` 为展示名；程序应按 `id` 匹配，尤其不要把现已拆为多个端点的 AGY 当作单行。**探测到产品与允许写入目标不是同一件事**：例如已安装 Qoder CLI 但缺少 skills 父目录，只报告安装证据。

| 选择器 | 用户级目录 | 正向同步条件 |
| --- | --- | --- |
| `codex` | `${CODEX_HOME:-~/.codex}/skills` | 目录存在，且有 CLI、`config.toml` 或已初始化的技能。仅按左列逻辑目标同步（含其物理别名），不把 `~/.agents/skills` 作为独立端点；不同于 OpenCode，这不是对该物理位置的禁写。 |
| `claude` | `~/.claude/skills` | 目录及 `claude` 可执行文件均存在；仅有兼容目录不能证明 Claude CLI 已安装。 |
| `gemini` | `~/.gemini/skills` | 目录存在，且有 `gemini` 或已有有效技能。 |
| `qoder` | `${QODER_CONFIG_DIR:-~/.qoder}/skills` | 目录存在，且有 `qoder`/`qodercli`、`settings.json`/`installation_id` 或有效技能；IDE/CLI 共用。 |
| `antigravity-global` | `~/.gemini/config/skills` | 新版原生目录存在、可用；不从迁移插件目录推断写权限。 |
| `antigravity`、`antigravity-cli` | `~/.gemini/antigravity/skills`、`~/.gemini/antigravity-cli/skills` | 旧目录存在，且有对应 `installation_id` 或已有技能；保留显式选择。 |
| `antigravity-t3@<完整 ID>` | `~/.t3/userdata/providers/antigravity/<ID>/config/skills` | 精确匹配目录名，不作前缀匹配；仅已有、可用的原生 skills 目录可写。 |
| `opencode` | `~/.config/opencode/skills` | `opencode` 可执行文件和 `~/.config/opencode` 已存在；原生 skills 缺失时，预览显示 mkdir，正式同步才创建。不写 Claude/共享兼容目录。 |

`all` 对 AGY 选择**新版全局或符合条件的旧目录，再加全部已发现的 T3 profile**。`antigravity-t3` 是所有 profile 的集合；没有 profile 时显式选择集合或未命中的精确 ID 退出 1，`all` 继续。逻辑路径映射同一物理目录时只操作一次。`unsync --agents all`、`remove` 也检查已知旧端点，不因新版目录出现而留下旧链接。

主配置与各 profile 的 `config/plugins/migrated-settings/skills` 是只读巡检路径。不能用选择器或目录别名提升为可写；`remove` 遇到直接或间接引用先列出全部路径并退出，不作部分删除。

## 产品范围和刷新

Claude、Gemini、Qoder 等产品也能发现项目内技能，Gemini/Codex 等还可能发现 `.agents/skills`。这些是**产品发现能力**，不会自动增加 manager 的逻辑端点；manager 不扫描工作区或项目父目录，也不向共享位置另铺一份链接。Qoder/Gemini 的活动会话可按各自产品规则 `/skills reload`，Codex 可新开会话；manager 不启动或重启应用。OpenCode shell 变更需新开终端并从新环境重启应用。

## 参考

- [Agent Skills 规范](https://agentskills.io/specification)
- [Codex skills](https://developers.openai.com/codex/skills) 与 [AGENTS.md](https://developers.openai.com/codex/guides/agents-md)
- [Claude Code skills](https://code.claude.com/docs/en/skills)
- [Gemini CLI skills](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/skills.md) 与 [创建指南](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/creating-skills.md)
- [Antigravity skills](https://antigravity.google/docs/skills)
- [Qoder Skills](https://docs.qoder.com/extensions/skills)、[CLI 创建与刷新](https://docs.qoder.com/cli/Skills)、[配置作用域](https://docs.qoder.com/cli/config-scope)
