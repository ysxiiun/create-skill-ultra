#!/usr/bin/env python3
"""只读检查跨端 skill 包的结构与元数据。

外部 frontmatter 不使用账本专用的 alias 兼容模式。
"""

from __future__ import annotations

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from registry_paths import IGNORED, checked_name

ALLOWED_FRONTMATTER = {
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
}

FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n?", re.DOTALL)
MARKDOWN_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def parse_frontmatter(content: str) -> tuple[dict[str, Any], str | None]:
    """读取起始分隔符之间的 YAML，不从正文推断缺失字段。

    参数：content 为入口文件全文。返回：(字段映射, 错误或 None)。
    """
    match = FRONTMATTER_RE.match(content)
    if not match:
        return {}, "SKILL.md must start with YAML frontmatter delimited by ---"

    return load_yaml_mapping(match.group(1))


def load_yaml_mapping(frontmatter_text: str) -> tuple[dict[str, Any], str | None]:
    """解析可移植的外部元数据，两种后端均拒绝引用别名。

    参数：frontmatter_text 为外部 YAML。返回：(字段映射, 错误或 None)。
    """
    try:
        import yaml

        if any(isinstance(event, yaml.AliasEvent) for event in yaml.parse(frontmatter_text)):
            return {}, "Invalid YAML frontmatter: aliases are not allowed"
        parsed = yaml.safe_load(frontmatter_text)
        return normalize_yaml_mapping(parsed)
    except ModuleNotFoundError:
        pass
    except yaml.YAMLError as exc:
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
        "No YAML parser available for frontmatter validation. Install PyYAML or Ruby/Psych.",
    )


def normalize_yaml_mapping(parsed: Any) -> tuple[dict[str, Any], str | None]:
    """确认 YAML 顶层为字符串键映射，不接受序列或标量。

    参数：parsed 为后端结果。返回：(字段映射, 错误或 None)。
    """
    if parsed is None:
        return {}, None
    if not isinstance(parsed, dict):
        return {}, "Frontmatter must parse to a YAML mapping"
    if not all(isinstance(key, str) for key in parsed):
        return {}, "Frontmatter keys must be strings"
    return parsed, None


def check_markdown_links(skill_path: Path, content: str) -> list[str]:
    """只核验本地 Markdown 引用，缺失时发出兼容性警告。

    参数：skill_path 为包根，content 为入口正文。返回：缺失文件警告列表。
    """
    warnings: list[str] = []
    for target in MARKDOWN_LINK_RE.findall(content):
        if (
            target.startswith("http://")
            or target.startswith("https://")
            or target.startswith("mailto:")
            or target.startswith("#")
        ):
            continue
        clean_target = target.split("#", 1)[0]
        if not clean_target:
            continue
        if not (skill_path / clean_target).exists():
            warnings.append(f"Missing referenced file: {target}")
    return warnings


def validate(skill_path: Path) -> dict[str, Any]:
    """检查包名、入口、层级、引用和伴随文件；可选项不合规只给警告。

    参数：skill_path 为待检查的目录。返回：状态及通过项、警告、错误列表。
    """
    skill_path = skill_path.resolve()
    failures: list[str] = []
    warnings: list[str] = []
    passed: list[str] = []

    if not skill_path.exists():
        return {
            "status": "fail",
            "skill_path": str(skill_path),
            "passed": [],
            "warnings": [],
            "failures": [f"Path does not exist: {skill_path}"],
        }
    if not skill_path.is_dir():
        return {
            "status": "fail",
            "skill_path": str(skill_path),
            "passed": [],
            "warnings": [],
            "failures": [f"Path is not a directory: {skill_path}"],
        }

    skill_md = skill_path / "SKILL.md"
    if not skill_md.exists():
        return {
            "status": "fail",
            "skill_path": str(skill_path),
            "passed": [],
            "warnings": [],
            "failures": ["Missing SKILL.md"],
        }

    nested_skill_files = []
    for directory, dirs, files in os.walk(skill_path):
        dirs[:] = sorted(set(dirs) - IGNORED(directory, dirs))
        if Path(directory) != skill_path and "SKILL.md" in files:
            nested_skill_files.append((Path(directory) / "SKILL.md").relative_to(skill_path))
    if nested_skill_files:
        failures.append(
            "Nested SKILL.md files are not portable because agents may scan them as separate skills: "
            + ", ".join(str(path) for path in nested_skill_files)
        )

    content = skill_md.read_text(encoding="utf-8")
    frontmatter, parse_error = parse_frontmatter(content)
    if parse_error:
        failures.append(parse_error)
    else:
        passed.append("SKILL.md frontmatter is present")

    if not parse_error:
        unexpected = sorted(set(frontmatter) - ALLOWED_FRONTMATTER)
        if unexpected:
            failures.append(
                "Unexpected top-level frontmatter fields: "
                + ", ".join(unexpected)
                + ". Move product-specific values under metadata or companion files."
            )
        else:
            passed.append("SKILL.md frontmatter uses portable field names")

        name = frontmatter.get("name")
        if not isinstance(name, str) or not name.strip():
            failures.append("Missing required frontmatter field: name")
        else:
            try:
                checked_name(name)
            except ValueError as exc:
                failures.append(str(exc))
            else:
                passed.append("Skill name is portable hyphen-case")
            if name != skill_path.name:
                failures.append(
                    f"Skill name '{name}' does not match directory '{skill_path.name}'"
                )
            else:
                passed.append("Skill name matches directory name")

        description = frontmatter.get("description")
        if not isinstance(description, str) or not description.strip():
            failures.append("Missing required frontmatter field: description")
        else:
            clean_description = description.strip()
            if len(clean_description) > 1024:
                failures.append(
                    f"Description is too long: {len(clean_description)} characters"
                )
            elif "<" in clean_description or ">" in clean_description:
                failures.append("Description cannot contain angle brackets")
            else:
                passed.append("Description is present and portable")
            trigger_terms = [
                "when",
                "use",
                "create",
                "update",
                "audit",
                "skill",
                "检查",
                "创建",
                "修复",
                "同步",
            ]
            if not any(term in clean_description.lower() for term in trigger_terms):
                warnings.append(
                    "Description may be too vague; include what the skill does and when to use it"
                )

        compatibility = frontmatter.get("compatibility")
        if isinstance(compatibility, str) and len(compatibility.strip()) > 500:
            failures.append("Compatibility field is longer than 500 characters")

    for warning in check_markdown_links(skill_path, content):
        warnings.append(warning)

    for companion in ["AGENTS.md", "CLAUDE.md", "GEMINI.md"]:
        if (skill_path / companion).exists():
            passed.append(f"{companion} exists")
        else:
            warnings.append(f"Missing optional all-agent companion file: {companion}")

    openai_yaml = skill_path / "agents" / "openai.yaml"
    if openai_yaml.exists():
        passed.append("agents/openai.yaml exists")
    else:
        warnings.append("Missing Codex UI metadata file: agents/openai.yaml")

    for dirname in ["references", "scripts", "templates", "assets"]:
        directory = skill_path / dirname
        if directory.exists() and not directory.is_dir():
            failures.append(f"{dirname} exists but is not a directory")

    scripts_dir = skill_path / "scripts"
    if scripts_dir.is_dir():
        for script in scripts_dir.iterdir():
            if not script.is_file():
                continue
            if script.suffix in {".py", ".sh"} and not os.access(script, os.X_OK):
                warnings.append(f"Script is not executable: {script.relative_to(skill_path)}")

    status = "fail" if failures else "warning" if warnings else "pass"
    return {
        "status": status,
        "skill_path": str(skill_path),
        "passed": passed,
        "warnings": warnings,
        "failures": failures,
    }


def print_text(result: dict[str, Any]) -> None:
    """输出可读的分组校验结果，省略空组。

    参数：result 为校验回执。返回：无。
    """
    print(f"status: {result['status']}")
    print(f"skill_path: {result['skill_path']}")
    for label in ["failures", "warnings", "passed"]:
        items = result[label]
        if not items:
            continue
        print(f"\n{label}:")
        for item in items:
            print(f"- {item}")


def main() -> int:
    """解析参数并打印只读结果；警告不会让安装验证失败。

    返回：失败为一，否则为零。
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_path", nargs="?", default=".")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    result = validate(Path(args.skill_path))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_text(result)
    return 1 if result["status"] == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())
