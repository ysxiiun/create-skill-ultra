#!/usr/bin/env python3
"""把公共仓库实体包链接到用户端点，或从该端点的归档回退。

传入外部包时与安装入口共用一次事务；默认仅作计划。
"""
from __future__ import annotations

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pathlib import Path

from agent_targets import SelectorError
from install_skill import ERRORS, RegistryParser, emit, install
from package_store import default_backup_root
from registry_paths import checked_name, is_in_registry
from skill_operations import operate


def sync(skill_path, agents, apply, restore, backup_root):
    """同步实体包或恢复已备份端点，保持独立 CLI 的分组报告形状。

    参数：skill_path 为包路径，agents 为选择器，apply 为写开关，restore 为恢复开关，backup_root 为备份根。返回：同步分组及详细结果。
    """
    path = skill_path.expanduser().absolute()
    if path.name in ("", "."):
        path = path.resolve()
    name = checked_name(path.name)
    raw = agents if isinstance(agents, str) else ",".join(sorted(agents))
    if is_in_registry(path) or restore:
        report = operate(name, raw, "restore" if restore else "sync", apply, backups=backup_root)
    else:
        report = install(str(path), "local", None, "", raw, apply, backups=backup_root)
    groups = {k: [] for k in ("synced", "restored", "planned", "skipped", "errors")}
    labels = {"linked": "synced", "planned": "planned", "restored": "restored", "error": "errors"}
    for row in report.get("sync_results", []):
        groups[labels.get(row["status"], "skipped")].append(row)
    return {**report, **groups}


def main():
    """执行独立同步或恢复入口，JSON 模式不混入预览日志。

    返回：成功为零，操作失败为一，非法选择器为二。
    """
    parser = RegistryParser(description=__doc__)
    parser.add_argument("skill_path", nargs="?", default=".")
    parser.add_argument("--agents", default="all")
    parser.add_argument("--backup-dir", type=Path, default=default_backup_root())
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = sync(Path(args.skill_path), args.agents, args.apply, args.restore, args.backup_dir.expanduser().absolute())
    except ERRORS as exc:
        emit({"error": str(exc)}, args.json)
        return 2 if isinstance(exc, SelectorError) else 1
    emit(report, args.json)
    return int(report.get("failed", False))


if __name__ == "__main__":
    raise SystemExit(main())
