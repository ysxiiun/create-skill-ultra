# GEMINI.md

`easy-skills-manager` 2.2.0 的入口是 `SKILL.md`。Gemini CLI 与 Antigravity 共享包格式，不共享同一个端点；各端路径见 `references/agent-matrix.md`。

- 管理范围仅用户级；不扫描工作区或项目父目录。检测用 `python3 scripts/detect_agents.py --markdown`，巡检用 `python3 scripts/manage_registry.py doctor --json`。
- `gemini` 选择 `~/.gemini/skills`。AGY 的 `all` 选择可用的 `~/.gemini/config/skills`，不可用时回退已准入的 `antigravity`、`antigravity-cli`，两种情形都再加入已发现的 T3 profile。
- `antigravity-t3` 选全部 profile；`antigravity-t3@<完整 ID>` 只选一端。主配置和 profile 下的 `plugins/migrated-settings/skills` 永远只读；若仍引用包，`remove` 拒绝删除。
- 链接直接指向公共 registry 的实体目录；registry 更新后无需另铺链接，产品发现缓存可在相应会话中刷新。本工具不重启 Agent。
