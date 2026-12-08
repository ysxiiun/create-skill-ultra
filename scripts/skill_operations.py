#!/usr/bin/env python3
"""集中执行端点变更和一次性记账，所有 CLI 共用同一事务与归属规则。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import os
import tarfile
from datetime import datetime, timezone
from pathlib import Path

from agent_targets import discover_targets, readonly_refs, select_targets
from opencode_profile import ensure_opencode_compat, inspect_opencode_compat
from package_store import (backup_existing, checked_backup_root, checked_registry_destination, default_backup_root,
                           displace, extract_backup, last_backup, publish)
from registry_manifest import load_manifest, transaction
from registry_paths import link_state, package_path, physical_key, physically_within


def now():
    """获取可排序的 UTC 时间，连续修改不受整秒精度影响。

    返回：ISO 格式的字符串。
    """
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def endpoint(target, package, operation, concrete, tx, backups):
    """计划或执行单个物理端点动作，解除前复核直接归属。

    参数：target 为端点，package 为实体包位置，operation 为动作，concrete 为单端授权，tx 为空表示预览，backups 为归档根。返回：逐端报告。
    """
    path = target.parent / package.name
    row = {"agent": target.agent, "target": str(path), "label": target.label}
    if target.role != "managed":
        return {**row, "status": "skipped", "reason": target.reason}
    state = link_state(path, package)
    row["state"] = state
    if operation == "sync" and not target.eligible:
        return {**row, "status": "skipped", "reason": target.reason}
    original = path.lstat() if tx and state != "missing" else None

    def unchanged():
        """在实际移动时复查父目录、末段 inode 及直接链接归属。

        返回：端点仍指向检查时的对象时为真。
        """
        return (physical_key(path.parent) == target.location_key and link_state(path, package) == state
                and os.path.samestat(original, path.lstat()))

    if operation == "unsync":
        if state not in ("ok", "broken"):
            return {**row, "status": "skipped", "reason": state}
        if tx:
            displace(tx, path, unchanged)
        return {**row, "status": "unlinked" if tx else "planned", "state": "missing" if tx else state, "note": "unlink"}
    if operation == "restore":
        backup, legacy = last_backup(path, backups)
        if not backup:
            return {**row, "status": "skipped", "reason": "backup file not found"}
        if state not in ("ok", "broken"):
            raise ValueError(f"恢复目标已漂移（{state}），保留现场：{path}")
        row["backup"] = str(backup)
        stage = tx.stage(path.parent) if tx else None
        extract_backup(backup, path, legacy, stage)
        if tx:
            if link_state(path, package) not in ("ok", "broken"):
                raise ValueError(f"恢复前目标已漂移：{path}")
            displace(tx, path, unchanged)
            restored = stage / path.name
            tx.note("restore", restored, path)
            restored.rename(path)
            tx.undo.append(lambda: path.rename(restored))
        return {**row, "status": "restored" if tx else "planned", "state": link_state(path, package) if tx else state, "note": "restore"}
    if state == "ok":
        return {**row, "status": "unchanged", "state": "linked", "reason": "symlink already correct"}
    if state in ("entity", "external") and not concrete:
        return {**row, "status": "skipped", "warning": True, "reason": f"{state} 冲突：只允许显式单个具体端点接管"}
    if not tx:
        return {**row, "status": "planned", "mkdir": str(target.parent) if target.mkdir else None,
                "note": "备份后接管" if state in ("entity", "external") else "创建直接链接"}
    if target.mkdir:
        tx.note("mkdir", target.parent)
        target.parent.mkdir()
        tx.undo.append(target.parent.rmdir)
    if state != "missing":
        if state in ("entity", "external"):
            backup = backup_existing(tx, "agent", path, backups)
            extract_backup(backup, path, False, None)
            row["backup"] = str(backup)
        displace(tx, path, unchanged)
    tx.note("link", path, package)
    path.symlink_to(package)
    tx.undo.append(path.unlink)
    return {**row, "status": "linked", "state": "linked"}


def apply_targets(package, raw, operation, targets, tx=None, backups=None):
    """按原始选择器处理实际结果；单端失败不回滚此前成功的端点。

    参数：package 为仓库包，raw 为选择器，operation 为动作，targets 为快照，tx 为空表示预览，backups 为归档根。返回：同步报告。
    """
    selected, concrete = select_targets(raw, targets, cleanup=operation != "sync")
    rows = []
    for target in selected:
        offset = len(tx.undo) if tx else 0
        try:
            rows.append(endpoint(target, package, operation, concrete, tx, backups or default_backup_root()))
        except (OSError, ValueError, RuntimeError, tarfile.TarError, EOFError) as exc:
            if tx:
                tx.rollback(offset)
            path = target.parent / package.name
            try:
                final = link_state(path, package)
            except OSError:
                final = "unobservable"
            rows.append({"agent": target.agent, "target": str(path), "status": "error", "reason": str(exc),
                         "state": "linked" if final == "ok" else final})
    report = {"sync_results": rows, "failed": any(r["status"] == "error" for r in rows)}
    requests = {key.strip() for key in raw.split(",")} if raw else set()
    if operation == "sync" and requests.intersection({"all", "opencode"}) and any(t.agent == "opencode" and t.eligible for t in targets):
        report["profile"] = inspect_opencode_compat()
        if tx:
            tx.after_commit = [lambda: report.update(profile=ensure_opencode_compat())]
    return report


def account(tx, package, targets, report, *, source=None, changed=False):
    """优先登记锁内逐端结果，只复查未选中的物理目录；无法观测时保留旧记录。

    参数：tx 为事务，package 为仓库包，targets 为已知端，report 为本次结果，source 为可选来源字段，changed 表示包内容已更换。返回：无。
    """
    entries = tx.data["skills"]
    if package.name not in entries and not (package / "SKILL.md").is_file():
        return
    if package.name not in entries and report["failed"] and not source and not any(r["status"] in ("linked", "unchanged", "restored", "unlinked") for r in report["sync_results"]):
        return
    stamp = now()
    entry = entries.setdefault(package.name, {})
    entry.setdefault("installed_at", stamp)
    entry.setdefault("updated_at", entry["installed_at"])
    if not entry.get("source"):
        entry.update(source=None, source_type="unknown")
    if source:
        entry.update(source)
        if "subdir" not in source:
            entry.pop("subdir", None)
    if changed:
        entry["updated_at"] = stamp
    previous = set(entry.get("synced_to", ()))
    results = {r["agent"]: r for r in report["sync_results"]}
    groups = {}
    for t in targets:
        if t.role == "managed":
            groups.setdefault(t.location_key, []).append(t)

    synced = set()
    for group in groups.values():
        physical = group[0].parent
        ids = [t.agent for t in group]
        old = previous.intersection(ids)
        row = next((results[k] for k in ids if k in results), None)
        if row:
            if row["status"] in ("linked", "unchanged"):
                synced.update(old | {row["agent"]})
            elif row["status"] == "error" and row["state"] in ("linked", "unobservable"):
                synced.update(old)
            elif row["status"] == "skipped" and row.get("state") == "ok":
                synced.update(old or {row["agent"]})
            continue
        try:
            if link_state(physical / package.name, package) == "ok":
                synced.update(old or {ids[0]})
        except OSError:
            # 无法观测不等于链接缺失；不让未选中端的权限或路径故障改写旧事实。
            synced.update(old)
    entry["synced_to"] = sorted(synced)


def check_takeover_source(name, origin, selected):
    """在任何安装、建目录或接管前排除会变更本地源树的端点，包括拟建链接。

    参数：name 为包名，origin 为本次或既有来源，selected 为全部已选端点。返回：无；物理重叠时抛出 ValueError。
    """
    if not origin or origin.get("source_type") != "local" or not origin.get("source"):
        return
    source = Path(origin["source"])
    for target in selected:
        if not target.eligible or target.role != "managed":
            continue
        path = target.parent / name
        inside = physically_within(path.parent, source)
        moves_source = not path.is_symlink() and physically_within(source, path)
        if inside or moves_source:
            raise ValueError(f"本地来源与拟写端点重叠：{source}、{path}；请从独立外部来源安装")


def operate(name, raw, operation, apply, *, source_dir=None, source=None, expected=None, backups=None):
    """统一正向安装、同步、解除、恢复与删除；预览无锁且不创建临时文件。

    参数：name 为包名，raw 为选择器，operation 为动作，apply 为写开关，source_dir 为预检来源，source 为来源字段，expected 为更新前来源快照，backups 可覆盖归档根。返回：逐端操作报告。
    """
    package = package_path(name)
    backups = backups or default_backup_root()

    def run(tx):
        """在预览或锁内重新发现端点和前置状态。

        参数：tx 为空时只读，否则为当前写事务。返回：操作报告。
        """
        package_path(name)
        targets = discover_targets()
        data = tx.data if tx else load_manifest()
        entry = data["skills"].get(name)
        if expected is not None and (entry is None or any(entry.get(k) != v for k, v in expected.items())):
            raise ValueError(f"来源在更新期间已改变：{name}，请重新预览")
        if operation == "remove":
            refs = readonly_refs(package, targets)
            if refs:
                raise ValueError("无法排除只读引用，未作删除：" + "；".join(refs))
            if entry is None and not package.exists() and not any(link_state(t.parent / name, package) == "broken" for t in targets if t.role == "managed"):
                raise ValueError(f"找不到包：{name}")
            if package.exists() and not (package / "SKILL.md").is_file():
                raise ValueError(f"拒绝删除没有 SKILL.md 的非包目录：{package}")
            report = apply_targets(package, "all", "unsync", targets, tx, backups)
            if report["failed"]:
                raise ValueError(f"未能安全解除全部链接：{report['sync_results']}")
            if tx:
                if package_path(name).exists():
                    original = package.lstat()
                    displace(tx, package, lambda: os.path.samestat(original, package_path(name).lstat()))
                tx.data["skills"].pop(name, None)
            return {**report, "remove": str(package)}
        if operation == "sync":
            checked_registry_destination(targets, package)
            checked_backup_root(backups, targets)
            selected, _ = select_targets(raw, targets)
            check_takeover_source(name, source or entry, selected)
            if source_dir is None and not (package / "SKILL.md").is_file():
                raise ValueError(f"仓库包缺少 SKILL.md：{package}")
        changed = publish(tx, source_dir, package, backups, targets) if tx and source_dir is not None else False
        report = apply_targets(package, raw, operation, targets, tx, backups)
        if tx and operation == "restore":
            # 拒绝恢复的端点必须连原账目一起保留；只有恢复成功的物理端点出账。
            restored = {r["agent"] for r in report["sync_results"] if r["status"] == "restored"}
            if entry is not None and restored:
                keys = {t.location_key for t in targets if t.agent in restored}
                restored_ids = {t.agent for t in targets if t.location_key in keys and t.role == "managed"}
                entry["synced_to"] = [key for key in entry["synced_to"] if key not in restored_ids]
        elif tx:
            account(tx, package, targets, report, source=source, changed=changed)
        report.update(registry_target=str(package), available_agents=[t.report() for t in targets if t.eligible])
        return report

    if not apply:
        return run(None)
    # 在任何可见变更前拒绝非法选择器；删除保护也在取锁后、解除链接前再次检查。
    targets = discover_targets()
    select_targets(raw, targets, cleanup=operation != "sync")
    if operation == "sync":
        checked_registry_destination(targets, package)
        checked_backup_root(backups, targets)
    if operation == "remove":
        refs = readonly_refs(package, targets)
        if refs:
            raise ValueError("无法排除只读引用，未作删除：" + "；".join(refs))
    with transaction(f"{operation} {name}") as tx:
        report = run(tx)
    return report
