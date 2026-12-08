#!/usr/bin/env python3
"""Repair structural files for a cross-agent skill package."""

from __future__ import annotations

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n?", re.DOTALL)


def parse_frontmatter(content: str) -> dict[str, str]:
    match = FRONTMATTER_RE.match(content)
    if not match:
        return {}
    parsed, error = load_yaml_mapping(match.group(1))
    if error:
        raise SystemExit(error)
    return {key: value for key, value in parsed.items() if isinstance(value, str)}


def load_yaml_mapping(frontmatter_text: str) -> tuple[dict[str, Any], str | None]:
    try:
        import yaml  # type: ignore[import-not-found]

        parsed = yaml.safe_load(frontmatter_text)
        return normalize_yaml_mapping(parsed)
    except ModuleNotFoundError:
        pass
    except Exception as exc:  # pragma: no cover - exact exception type depends on parser
        return {}, f"Invalid YAML frontmatter: {exc}"

    if shutil.which("ruby"):
        ruby_code = (
            'require "json"; require "yaml"; begin; '
            "data = YAML.safe_load(STDIN.read, permitted_classes: [], "
            "permitted_symbols: [], aliases: false); "
            "STDOUT.write(JSON.generate(data)); "
            'rescue Exception => e; STDERR.write("#{e.class}: #{e.message}"); exit 1; end'
        )
        completed = subprocess.run(
            ["ruby", "-e", ruby_code],
            input=frontmatter_text,
            text=True,
            capture_output=True,
            check=False,
        )
        if completed.returncode != 0:
            message = completed.stderr.strip() or completed.stdout.strip()
            return {}, f"Invalid YAML frontmatter: {message}"
        try:
            parsed = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            return {}, f"Invalid YAML parser output: {exc}"
        return normalize_yaml_mapping(parsed)

    return (
        {},
        "No YAML parser available for frontmatter parsing. Install PyYAML or Ruby/Psych.",
    )


def normalize_yaml_mapping(parsed: Any) -> tuple[dict[str, Any], str | None]:
    if parsed is None:
        return {}, None
    if not isinstance(parsed, dict):
        return {}, "Frontmatter must parse to a YAML mapping"
    if not all(isinstance(key, str) for key in parsed):
        return {}, "Frontmatter keys must be strings"
    return parsed, None


def yaml_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def title_from_name(name: str) -> str:
    return " ".join(part.capitalize() for part in name.split("-"))


def companion_content(filename: str, name: str) -> str:
    if filename == "AGENTS.md":
        return f"""# AGENTS.md

Guidance for Codex and other agents that read shared project instructions.

## Skill Package

`{name}` is an Agent Skill. Use `SKILL.md` as the entrypoint and keep detailed references one hop away under `references/`.

## Development Rules

- Keep `SKILL.md` frontmatter portable.
- Keep the main skill body concise.
- Validate the package before syncing or publishing.
"""
    if filename == "CLAUDE.md":
        return f"""# CLAUDE.md

Guidance for Claude Code when working in this skill package.

## Skill Package

`{name}` uses the Agent Skills `SKILL.md` format. Keep Claude-specific behavior in this file or focused references unless the user explicitly requests a Claude-only skill.

## Development Rules

- Preserve the skill name and directory name.
- Keep product-specific metadata out of portable frontmatter.
- Validate before packaging or syncing.
"""
    return f"""# GEMINI.md

Guidance for Gemini CLI and Antigravity when working in this skill package.

## Skill Package

`{name}` is designed for the portable Agent Skills format. Gemini and Antigravity should use `SKILL.md` as the skill entrypoint and this file only for local package guidance.

## Development Rules

- Prefer `.agents/skills` for workspace portability.
- Keep Gemini/Antigravity-specific details out of portable frontmatter.
- Reload skills after installing or updating the package.
"""


def openai_yaml_content(name: str, description: str) -> str:
    display_name = title_from_name(name)
    short_description = description[:60].rstrip() or f"Use {display_name}"
    default_prompt = f"Use ${name} for this task."
    return "\n".join(
        [
            "interface:",
            f"  display_name: {yaml_quote(display_name)}",
            f"  short_description: {yaml_quote(short_description)}",
            f"  default_prompt: {yaml_quote(default_prompt)}",
            "",
            "policy:",
            "  allow_implicit_invocation: true",
            "",
        ]
    )


def repair(skill_path: Path, apply: bool) -> list[str]:
    skill_path = skill_path.resolve()
    skill_md = skill_path / "SKILL.md"
    if not skill_md.exists():
        raise SystemExit(f"Missing SKILL.md: {skill_md}")

    frontmatter = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
    name = frontmatter.get("name") or skill_path.name
    description = frontmatter.get("description") or f"Use {name} for its documented workflow."

    actions: list[str] = []
    for filename in ["AGENTS.md", "CLAUDE.md", "GEMINI.md"]:
        target = skill_path / filename
        if target.exists():
            continue
        actions.append(f"create {target.relative_to(skill_path)}")
        if apply:
            target.write_text(companion_content(filename, name), encoding="utf-8")

    agents_dir = skill_path / "agents"
    openai_yaml = agents_dir / "openai.yaml"
    if not openai_yaml.exists():
        actions.append("create agents/openai.yaml")
        if apply:
            agents_dir.mkdir(parents=True, exist_ok=True)
            openai_yaml.write_text(openai_yaml_content(name, description), encoding="utf-8")

    if not actions:
        actions.append("no structural repairs needed")
    return actions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_path", nargs="?", default=".")
    parser.add_argument("--apply", action="store_true", help="Write changes")
    args = parser.parse_args()

    actions = repair(Path(args.skill_path), args.apply)
    print("mode: apply" if args.apply else "mode: dry-run")
    for action in actions:
        print(f"- {action}")
    if not args.apply:
        print("\nRun again with --apply after user confirmation to write repairs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
