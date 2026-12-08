# GEMINI.md

Guidance for Gemini CLI and Antigravity when working in this skill package.

## Skill Package

`{{skill_name}}` is designed for the portable Agent Skills format. Gemini and Antigravity should use `SKILL.md` as the skill entrypoint and this file only for local package guidance.

## Development Rules

- Prefer `.agents/skills` for workspace portability.
- Keep Gemini/Antigravity-specific details out of portable frontmatter.
- Run `/skills reload` or the equivalent reload command after installing or updating the skill.
