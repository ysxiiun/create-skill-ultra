# Native Creator Routing

`easy-skills-manager` augments native skill creation. It does not replace the current agent's own creator.

## General Rule

When creating a skill:

1. Use the current agent's native skill creator or native skill authoring guidance first.
2. Then run the all-agent normalization pass from this skill.
3. Validate the result.
4. Ask whether to sync.

Do not shell out to other agent CLIs just to make them create files. Other agents are reference targets, not required co-authors.

## Codex

If running in Codex and `$skill-creator` is available, use it or follow its local instructions first. Codex-specific UI metadata belongs in `agents/openai.yaml`, not in top-level `SKILL.md` frontmatter.

## Claude Code

If running in Claude Code, use the Claude skill-creator workflow or Claude Code skill docs first. Claude supports some extra fields and invocation controls, but a multi-agent skill should keep the default frontmatter portable.

## Gemini CLI

If running in Gemini CLI, use the built-in skill creation flow when available. Gemini CLI supports skill discovery, activation, and `/skills reload`; it also supports `.agents/skills` as a portable alias.

## Antigravity

使用 Antigravity 自身的 skill 创建流程或 Customizations。2.2.0 中，创建方式不决定同步目标：`all` 优先新版全局目录，加上已发现的 T3 profile；旧桌面和 CLI 保留为独立显式选择器。迁移插件目录仅巡检。

## OpenCode

优先使用当前 OpenCode 会话的 skill 编写指引。manager 只写用户原生端点 `~/.config/opencode/skills`；不要为了创建或检测而启动其他 CLI。

## Qoder

If running in Qoder IDE or CLI, use its native skill creation flow when available, or follow the official Qoder Skills authoring guidance. Both use a directory containing `SKILL.md` with `name` and `description`. Sync target `qoder` uses the user-level `skills/` directory; see `references/agent-matrix.md` for paths. In a running Qoder CLI session, use `/skills reload` and `/skills` to refresh and inspect discovery. Do not invoke another Qoder session merely to create the skill.

## Existing Skill Audit

Native creator routing is not required for read-only audits. For audits, run `scripts/validate_skill_package.py` and inspect the result before proposing repairs.
