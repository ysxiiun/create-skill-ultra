# CLAUDE.md

本文档为 Claude Code 在本仓库中工作提供指引。

## Skill Package

`easy-skills-manager` 是多 agent skill 全生命周期管理工具，覆盖安装、创建、更新、列表、审计、修复与多端同步。Claude Code 应先遵循本端 skill 创建规范，再按 `references/portability-rules.md` 做跨端归一化。

## Public Registry

- 所有 skill 统一安装到 `~/.easy-skills/registry/`，通过 symlink 同步到各 agent skill 目录。
- `~/.easy-skills/manifest.yaml` 追踪安装来源、时间和同步状态。
- 不支持直接复制到 agent 目录；传入非 registry 路径时自动先 install 再 symlink。
- 未指定 skill 路径时，按优先级查找：当前目录 → 公共仓库 → 报错。

## Boundaries

- 不把 Claude-only frontmatter 写入通用 `SKILL.md`。
- 修复已有 skill 前必须先输出检查结论，并等待用户确认。
- 同步到 `~/.claude/skills` 之前必须先询问用户。
- 不直接操作 `~/.easy-skills/manifest.yaml` 以外的方式管理安装状态。
