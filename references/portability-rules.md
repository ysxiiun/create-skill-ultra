# Portability Rules

Use these rules whenever creating, updating, auditing, or repairing a skill for multiple agents.

## Frontmatter

Use the narrowest portable frontmatter by default:

```yaml
---
name: skill-name
description: What the skill does and when to use it.
---
```

Allowed portable fields:

- `name`
- `description`
- `license`
- `compatibility`
- `metadata`
- `allowed-tools`

Avoid top-level fields such as `version`, `author`, `tags`, or product-specific toggles. If needed, put them under `metadata` or an agent-specific file.

Rules:

- `name` must be lowercase hyphen-case, 1-64 characters, no leading/trailing hyphen, no consecutive hyphen.
- `name` should match the skill directory.
- `description` must be non-empty, <=1024 characters, and explain both what the skill does and when to use it.
- Do not use angle brackets in `description`.
- Keep trigger words near the start so shortened skill lists still match.

## Skill Body

Keep `SKILL.md` as a routing and workflow entrypoint:

- Put universal steps in `SKILL.md`.
- Put per-agent details in `references/agent-matrix.md` or a focused reference file.
- Put long examples, matrices, schemas, and checklists in `references/`.
- Keep references one hop from `SKILL.md`; avoid reference files that require deep chaining.
- Do not duplicate the same rule in both `SKILL.md` and references unless it is a critical invariant.

## Agent-Specific Files

For all-agent skills, create these when useful:

- `AGENTS.md`: shared repo guidance for Codex, Qoder, and other agents that support it.
- `CLAUDE.md`: Claude Code guidance and constraints.
- `GEMINI.md`: Gemini CLI and Antigravity guidance.
- `agents/openai.yaml`: Codex UI metadata and invocation policy.

These files should be short. They should describe the skill package and local development rules, not repeat the whole `SKILL.md`.

## Scripts

Scripts should be deterministic and safe:

- Accept paths as arguments; do not hardcode user-specific paths.
- Default to dry-run for mutating operations.
- Require explicit `--apply` for writes, repairs, sync, deletes, or overwrites.
- Print actionable errors and skipped reasons.
- Avoid third-party dependencies unless the skill truly needs them.
- 2.2.0 安装时忽略运行元数据、版本库和缓存，保留包内有效相对链接；拒绝断链、外指、循环或与 registry 重叠的来源。不要把运行时依赖放到忽略项里。
- 目录更新使用同卷原子交换；端点接管的原始实体或链接文本按物理目标分别归档。不要把备份放在被备份的目录里。
- Do not place template files at any nested path named `SKILL.md`; Codex scans installed skill trees recursively and may treat nested templates as real skills. Use names such as `skill.md.template`.

## Audit Status

Use this status model:

- `pass`: core standard and all expected all-agent files are valid.
- `warning`: skill works but has portability gaps, missing companion files, non-executable scripts, or avoidable clutter.
- `fail`: core `SKILL.md` standard is invalid or cross-agent loading is likely to break.

## Repair Boundary

Structural repair may:

- Add missing `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`.
- Add missing `agents/openai.yaml`.
- Create missing standard directories only if needed.
- Move safe metadata under `metadata` only after user confirmation.

Structural repair must not:

- Rewrite the skill's business purpose.
- Change trigger policy from explicit to implicit or implicit to explicit without user confirmation.
- Delete content unless the user explicitly approves the exact deletion.
- Sync to any agent before the user chooses sync targets.

## Public Registry and Symlinks

All skills are installed to `~/.easy-skills/registry/` and synced to agent directories via symlink. This means:

- Skills in the registry must be self-contained. Do not use relative paths that reference files outside the skill directory.
- Symlinks are transparent to agents — they read the skill as if it were a real directory.
- Redundant agent-specific files (e.g., `CLAUDE.md` present in a Codex-targeted sync) do not break loading — agents ignore files they don't recognize.
- Do not place absolute paths or user-specific paths inside `SKILL.md` or reference files. Use relative paths within the skill.
- When a skill is updated in the registry, all symlinked agents see the change immediately. No re-sync needed.
- The registry tracks metadata in `~/.easy-skills/manifest.yaml` (source, type, install time, sync targets).

### Sync is Always via Registry

Direct copy-to-agent sync is not supported. All sync operations go through the registry:

1. `install_skill.py` copies the skill into the registry.
2. `sync_to_agents.py` creates symlinks from agent directories to the registry.
3. If `sync_to_agents.py` receives a path not in the registry, it auto-installs first.

### Default Skill Lookup

When an operation does not specify a skill path:

1. Check if the current directory is a skill (has `SKILL.md`).
2. Check if `~/.easy-skills/registry/` contains a matching skill name.
3. If neither, report an error.
