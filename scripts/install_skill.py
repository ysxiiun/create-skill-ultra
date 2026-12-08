#!/usr/bin/env python3
"""从本地、GitHub 或已授权脚本安装实体包，再按原始选择器同步。

预览不执行脚本或 Git，不分配暂存目录；实际抓取和预检在写锁之外。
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
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from agent_targets import SelectorError, discover_targets, select_targets
from opencode_profile import inspect_opencode_compat
from package_store import checked_backup_root, checked_registry_destination, default_backup_root
from registry_paths import IGNORED, canonical_disk_path, checked_name, package_digest, package_path, physically_within, registry_dir, reject_overlap
from skill_operations import check_takeover_source, operate
from validate_skill_package import parse_frontmatter, validate

GITHUB = re.compile(r"(?:(?:https?://github\.com/|git@github\.com:))?([\w.-]+)/([\w.-]+)/?", re.ASCII)
ERRORS = (ValueError, RuntimeError, OSError, subprocess.SubprocessError, tarfile.TarError, EOFError)


class RegistryParser(argparse.ArgumentParser):

    """用法错误保留 argparse 的退出码，JSON 模式也只产生一个结构化对象。

    @since 2026-12-08
    @author Easy Coding With Qoder
    """

    def error(self, message):
        """以调用者选择的格式报告参数错误。

        参数：message 为 argparse 的原始说明。返回：不返回，以状态二退出。
        """
        if "--json" in sys.argv[1:]:
            print(json.dumps({"error": message}, ensure_ascii=False))
            self.exit(2)
        super().error(message)


def fetch_from_github(url, temp_dir, subdir):
    """浅克隆并限定所选子目录的最终物理位置。

    参数：url 为已验证地址，temp_dir 为获取暂存根，subdir 为可选仓内相对路径。返回：单包源目录。
    """
    clone = temp_dir / "clone"
    result = subprocess.run(["git", "clone", "--depth", "1", "--", url, str(clone)], capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError(f"git clone 失败：{result.stderr.strip()}")
    path = (clone / (subdir or ".")).resolve(strict=True)
    if not path.is_relative_to(clone.resolve()) or not (path / "SKILL.md").is_file():
        raise ValueError("所选仓库目录不是单包或已越界；多包仓库请指定 --subdir")
    return path


def fetch_from_script(script, script_agent, temp_dir):
    """运行用户显式指定的脚本，必须且只能产出一个入口文件。

    参数：script 为可执行文件，script_agent 为来源提示，temp_dir 为暂存根。返回：唯一包的目录。
    """
    out = temp_dir / "script_output"
    out.mkdir()
    result = subprocess.run([str(script)], cwd=out, env={**os.environ, "SKILL_OUTPUT_DIR": str(out), "SKILL_AGENT": script_agent},
                            capture_output=True, text=True, timeout=300)
    if result.returncode:
        raise ValueError(f"安装脚本退出 {result.returncode}：{result.stderr.strip()}")
    matches = list(out.rglob("SKILL.md"))
    if len(matches) != 1 or not matches[0].resolve().is_relative_to(out.resolve()):
        raise ValueError(f"脚本必须产出一个有效包，发现 {len(matches)} 个")
    return matches[0].parent


def install(source, source_type, script_path, script_agent, agents, apply, subdir=None, *, expected_name=None, expected=None, backups=None):
    """分离来源计划与获取，安装和链接只提交一次账本。

    参数：source 为来源，source_type 可强制类型，script_path/script_agent 为脚本选项，agents 为原始选择器，apply 为写开关，subdir 为仓内子路径，expected_name/expected 为更新时的名称和来源，backups 为备份目录。返回：安装与逐端报告。
    """
    targets = discover_targets()
    selected, _ = select_targets(agents, targets)
    checked_registry_destination(targets, package_path(expected_name) if expected_name is not None else None)
    checked_backup_root(backups or default_backup_root(), targets)
    local = Path(source).expanduser()
    kind = source_type or ("github" if GITHUB.fullmatch(source) and not local.exists() else "local")
    if subdir is not None and (kind != "github" or not subdir or PurePosixPath(subdir).is_absolute() or ".." in PurePosixPath(subdir).parts or "\\" in subdir):
        raise ValueError("--subdir 必须是 GitHub 仓库内的相对目录")
    origin = {"source_type": kind, "source": source}
    if subdir is not None:
        origin["subdir"] = subdir
    script = None
    url = source
    if kind == "github":
        match = GITHUB.fullmatch(source)
        if not match or any(part in (".", "..") for part in match.groups()):
            raise ValueError("无效 GitHub 地址")
        if not source.startswith(("http://", "https://", "git@")):
            url = "https://github.com/" + source
    elif kind == "script":
        if not script_path:
            raise ValueError("script 来源需要 --script")
        script = Path(script_path).expanduser().resolve()
        if not script.is_file() or not os.access(script, os.X_OK):
            raise ValueError(f"脚本不存在或不可执行：{script}")
        origin.update(script=str(script), script_agent=script_agent)
    elif kind == "local":
        logical = local.absolute()
        if logical.is_relative_to(registry_dir()) or physically_within(logical.parent, registry_dir()):
            raise ValueError(f"来源位于 registry：{logical}；请从外部可信来源重装")
        local = canonical_disk_path(local.resolve(strict=True))
        reject_overlap(local, package_path(local.name))
        origin["source"] = str(local)
        check_takeover_source(local.name, origin, selected)
    else:
        raise ValueError(f"未知来源：{kind}")

    result = {**origin, "installed": False, "apply": apply}
    if kind != "local" and not apply:
        display = expected_name or "<待获取名称>"
        result.update(skill_name=expected_name, validation={"status": "pending"}, registry_target=str(registry_dir() / display),
                      reason="待获取后确定包名并校验；未执行脚本或克隆", available_agents=[t.report() for t in targets if t.eligible],
                      sync_results=[{"agent": t.agent, "target": str(t.parent / display), "status": "planned" if t.eligible else "skipped",
                                     "mkdir": str(t.parent) if t.mkdir else None, "reason": t.reason} for t in selected])
        requested = {key.strip() for key in agents.split(",")} if agents else set()
        if requested.intersection({"all", "opencode"}) and any(t.agent == "opencode" and t.eligible for t in targets):
            result["profile"] = inspect_opencode_compat()
        return result

    def install_dir(path):
        """检查实际发布名称，警告不阻断安装。

        参数：path 为已按真实名称放置的源目录。返回：安装报告，失败含结构校验详情。
        """
        name = checked_name(path.name)
        if expected_name is not None and expected_name != name:
            raise ValueError(f"更新来源已改名：期望 {expected_name}，实际 {name}")
        validation = validate(path)
        result.update(skill_name=name, validation=validation)
        if validation["status"] == "fail":
            return {**result, "reason": "validation failed", "failed": True}
        report = operate(name, agents, "sync", apply, source_dir=path, source=origin, expected=expected, backups=backups)
        return {**result, **report, "installed": apply, "registry_path": report["registry_target"], "reason": "" if apply else "dry-run mode"}

    if kind == "local":
        package_digest(local)
        return install_dir(local)
    with tempfile.TemporaryDirectory(prefix="easy-skills-fetch-") as tmp:
        root = Path(tmp)
        fetched = fetch_from_github(url, root, subdir) if kind == "github" else fetch_from_script(script, script_agent, root)
        package_digest(fetched)
        front, error = parse_frontmatter((fetched / "SKILL.md").read_text(encoding="utf-8"))
        if error:
            raise ValueError(error)
        named = root / "named" / checked_name(front.get("name"))
        shutil.copytree(fetched, named, symlinks=True, ignore=IGNORED)
        return install_dir(named)


def emit(result, as_json):
    """一次输出完整 JSON，或以简洁文本报告相关计划与错误。

    参数：result 为操作结果，as_json 为输出格式。返回：无。
    """
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif isinstance(result, dict):
        for key, value in result.items():
            if key != "available_agents":
                print(f"{key}: {value}" if not isinstance(value, (list, dict)) else f"{key}: {json.dumps(value, ensure_ascii=False)}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    """解析安装参数；合法预览为零，操作失败为一，非法用法为二。

    返回：进程退出码。
    """
    parser = RegistryParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("--source-type", choices=("local", "github", "script"))
    parser.add_argument("--subdir")
    parser.add_argument("--script")
    parser.add_argument("--script-agent", default="")
    parser.add_argument("--agents")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = install(args.source, args.source_type, args.script, args.script_agent, args.agents, args.apply, args.subdir)
    except ERRORS as exc:
        emit({"error": str(exc)}, args.json)
        return 2 if isinstance(exc, SelectorError) else 1
    emit(result, args.json)
    return int(result.get("failed", False))


if __name__ == "__main__":
    raise SystemExit(main())
