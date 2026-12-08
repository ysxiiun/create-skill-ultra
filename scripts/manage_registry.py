#!/usr/bin/env python3
"""管理 v1 公共仓库；list、info、doctor 与所有预览均不写文件。

目录的归属来自本次端点探测，而不是 manifest 中的任意路径。
"""
from __future__ import annotations

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json
import os
from pathlib import Path

from agent_targets import SelectorError, discover_targets, readonly_index
from install_skill import ERRORS, RegistryParser, emit, install
from opencode_profile import inspect_opencode_compat
from registry_manifest import load_manifest, read_view
from registry_paths import NAME_RE, checked_name, link_state, manager_root, package_digest, package_path, registry_dir, reject_overlap
from skill_operations import operate


def info(name):
    """显示磁盘或账本中的包、可写端状态、只读引用及无法判断的路径。

    参数：name 为合法包名。返回：与 v1 详情兼容的对象；不存在时报错。
    """
    package = package_path(name)
    entry = load_manifest()["skills"].get(name)
    if entry is None and not package.exists():
        raise ValueError(f"找不到包：{name}")
    data = dict(entry or {"source": None, "source_type": "unknown", "synced_to": []})
    links, errors, scan_errors = {}, {}, {}
    targets = discover_targets(scan_errors)
    for t in targets:
        if t.role != "managed":
            continue
        try:
            state = link_state(t.parent / name, package)
        except OSError as exc:
            links[t.agent] = "unobservable"
            errors[t.agent] = str(exc)
            continue
        if state != "missing" or t.agent in data["synced_to"]:
            links[t.agent] = state
    for agent, (path, detail) in scan_errors.items():
        links[agent] = "unobservable"
        errors[agent] = f"{path}: {detail}"
    for key in data["synced_to"]:
        links.setdefault(key, "unknown")
    refs, uncertain, registry_errors = readonly_index(targets)
    return {**data, "name": name, "registry_path": str(package), "exists_on_disk": (package / "SKILL.md").is_file(),
            "in_manifest": entry is not None, "links": links, "link_errors": errors,
            "readonly_references": sorted({path for _, path in refs.get(name, ())}),
            "readonly_uncertain": sorted({path for _, path in uncertain}),
            "registry_errors": {str(p): error for p, error in registry_errors.items()}}


def doctor(name=None):
    """对账本、仓库、已知端点的并集作只读巡检；从不获取不可比较的来源。

    参数：name 可限定一个包。返回：稳定排序的 findings、健康状态与 profile 提示。
    """
    if name is not None:
        checked_name(name)
    lock = manager_root() / "manager.lock"
    while True:
        with read_view() as state:
            if state == "active":
                row = {"code": "transaction_in_progress", "skill": name, "path": str(lock), "endpoint": None,
                       "expected": "写事务结束后巡检", "actual": "写者持锁，本次未对账", "level": "info", "severity": "info"}
                return {"ok": True, "findings": [row], "profile": inspect_opencode_compat(), "readonly_targets": []}
            result = doctor_snapshot(name)
            # 首个写者若在无锁读取期间建锁，舍弃可能跨越提交点的结果，在稳定锁上重查。
            if state == "locked" or not lock.exists():
                return result


def doctor_snapshot(name):
    """检查单次账本与磁盘视图；由 doctor 判断是否跨越首次建锁。

    参数：name 为已校验的包名或 None。返回：巡检报告，不进行修复。
    """
    root = registry_dir()
    scan_errors = {}
    targets = discover_targets(scan_errors)
    findings = []

    def finding(code, skill, path, expected, actual, endpoint=None, level="error"):
        """记录统一格式的问题或提示。

        参数：code 为稳定代码，skill 为包名，path 为位置，expected/actual 为期望与实际，endpoint 为端点，level 为严重度。返回：无。
        """
        findings.append({"code": code, "skill": skill, "path": str(path), "endpoint": endpoint,
                         "expected": expected, "actual": actual, "level": level, "severity": level})

    try:
        entries = load_manifest()["skills"]
    except ERRORS as exc:
        entries = {}
        finding("manifest_invalid", name, manager_root() / "manifest.yaml", "valid v1", str(exc))
    journal = manager_root() / "pending-transaction.json"
    if journal.exists():
        try:
            record = json.loads(journal.read_bytes())
        except (OSError, ValueError) as exc:
            record = str(exc)
        finding("interrupted_transaction", name, journal, "no pending transaction", record)

    refs, uncertain, registry_errors = readonly_index(targets)
    for agent, path in uncertain:
        finding("readonly_unresolved", name, path, "可完整巡检的只读目录", "无法安全判定引用", agent)
    names = {name} if name is not None else set(entries) | {k for k in refs if NAME_RE.fullmatch(k) and len(k) <= 64}
    reported_errors = set()
    if name is None:
        parents = [(t.agent, t.parent) for t in targets]
        if root not in registry_errors:
            parents.insert(0, (None, root))
        for agent, parent in parents:
            try:
                children = list(parent.iterdir())
            except FileNotFoundError:
                continue
            except OSError as exc:
                scan_errors[agent] = (parent, str(exc))
                continue
            for p in children:
                if p.name.startswith("."):
                    continue
                if NAME_RE.fullmatch(p.name) and len(p.name) <= 64:
                    names.add(p.name)
                elif agent is None:
                    finding("invalid_name", p.name, p, "合法包名", p.name)
    for skill in sorted(names):
        package = root / skill
        try:
            package = package_path(skill)
            present = package.is_dir()
            valid = present and (package / "SKILL.md").is_file()
        except ValueError as exc:
            finding("invalid_package", skill, package, "直接实体目录", str(exc))
            continue
        except OSError as exc:
            # 父项是文件时可以确认子包不存在；权限错误则不能据此断定缺包。
            present = valid = False if isinstance(exc, NotADirectoryError) else None
            if root not in registry_errors:
                registry_errors[package] = str(exc)
        entry = entries.get(skill)
        if present and not valid:
            finding("invalid_package", skill, package, "SKILL.md", "missing")
        if valid and entry is None:
            finding("disk_only", skill, package, "manifest entry", None)
        if entry is not None and valid is False:
            finding("manifest_only", skill, package, "valid package", None)
        ids = set((entry or {}).get("synced_to", []))
        recorded_paths = {t.location_key for t in targets if t.agent in ids and t.role == "managed"}
        observed = False
        for t in targets:
            if t.role != "managed":
                continue
            path = t.parent / skill
            try:
                state = link_state(path, package)
            except OSError as exc:
                finding("endpoint_unobservable", skill, path, "可读取端点条目及其直接归属", str(exc), t.agent)
                reported_errors.add(t.agent)
                continue
            observed |= state != "missing"
            if state == "broken":
                finding("broken_link", skill, path, "ok", state, t.agent)
            elif state == "ok" and t.location_key not in recorded_paths:
                finding("unrecorded_link", skill, path, "recorded", state, t.agent)
            elif state in ("entity", "external") and (valid or entry is not None):
                finding("entity_drift" if state == "entity" else "wrong_link", skill, path, "ok", state, t.agent)
            elif state == "missing" and t.agent in ids:
                finding("missing_link", skill, path, "ok", state, t.agent)
            elif state not in ("ok", "missing") and entry is None and not valid:
                finding("agent_only", skill, path, "unmanaged", state, t.agent, "info")
        for key in ids - {t.agent for t in targets if t.role == "managed"}:
            finding("unknown_endpoint", skill, package, "known endpoint", key, key)
        for endpoint_id, ref in refs.get(skill, ()):
            finding("readonly_reference", skill, ref, "只读，禁止删除来源包", str(package), endpoint_id, "info")
            observed = True
        if name is not None and not observed and valid is False and entry is None:
            finding("not_found", skill, package, "known skill", None)
        if entry is None:
            continue
        source = entry.get("source")
        if entry.get("source_type") != "local" or not source or not Path(source).is_absolute():
            finding("not_comparable", skill, package, "可信的绝对本地来源", entry.get("source_type"), level="info")
            continue
        src = Path(source)
        try:
            reject_overlap(src, package)
            expected = package_digest(src)
            if valid:
                actual = package_digest(package)
                if expected != actual:
                    finding("source_differs", skill, src, expected, actual)
        except (OSError, RuntimeError, ValueError) as exc:
            finding("source_unavailable", skill, src, "可信且可读的本地包", str(exc))
    for agent, (path, error) in scan_errors.items():
        if agent is None:
            registry_errors[path] = error
        elif agent not in reported_errors:
            finding("endpoint_unobservable", name, path, "可枚举目录", error, agent)
    for path, error in registry_errors.items():
        finding("registry_unobservable", name, path, "可完整枚举的 registry", error)
    profile = inspect_opencode_compat()
    if profile["status"] != "enabled" and any(t.agent == "opencode" and t.eligible for t in targets):
        finding("opencode_compat", name, profile["path"] or "$SHELL", profile["command"], profile["status"], "opencode", "info")
    findings.sort(key=lambda r: (r["skill"] or "", r["code"], r["path"], r["endpoint"] or ""))
    readonly = [{"endpoint": t.agent, "role": t.role, "path": str(t.parent),
                 "exists": None if t.agent in scan_errors else t.parent.is_dir()}
                for t in targets if t.role == "read_only"]
    return {"ok": not any(r["level"] == "error" for r in findings), "findings": findings, "profile": profile, "readonly_targets": readonly}


def update(name, apply):
    """从可信的原记录重新获取，锁内核对来源，链接由实体切换立即生效。

    参数：name 为包名，apply 为写开关。返回：安装报告；不推断遗留来源或自动重跑脚本。
    """
    package = package_path(name)
    row = load_manifest()["skills"].get(name, {})
    expected = {k: row.get(k) for k in ("source_type", "source", "subdir")}
    kind, source = expected["source_type"], expected["source"]
    if kind not in ("local", "github") or not source:
        raise ValueError(f"{name} 无可自动更新的来源；请从外部可信来源重装（脚本需显式运行）")
    if kind == "local":
        if not Path(source).is_absolute():
            raise ValueError("相对来源无法确定，请从外部可信来源重装")
        reject_overlap(Path(source), package)
    return install(source, kind, None, "", None, apply, expected["subdir"], expected_name=name, expected=expected)


def main():
    """解析前置或后置 JSON 开关；名称在任何目标路径或账本操作之前验证。

    返回：成功或纯提示为零，确定异常为一，参数用法错误为二。
    """
    parser = RegistryParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    subs = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ("list", "info", "remove", "update", "sync", "unsync", "doctor"):
        sub = subs.add_parser(cmd)
        sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if cmd != "list":
            sub.add_argument("name", nargs="?" if cmd == "doctor" else None)
        if cmd in ("sync", "unsync"):
            sub.add_argument("--agents", default="all")
        if cmd in ("remove", "sync", "unsync", "update"):
            sub.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        name = checked_name(args.name) if getattr(args, "name", None) is not None else None
        if args.cmd == "list":
            result = load_manifest()["skills"]
            if not args.json:
                print(f"Installed skills ({len(result)}):")
                for key, row in sorted(result.items()):
                    print(f"  {key}: {row.get('source')} ({row.get('source_type', 'unknown')}); synced: {', '.join(row['synced_to']) or 'none'}; installed: {row.get('installed_at', '?')}")
                root = registry_dir()
                if root.is_dir():
                    for p in sorted(root.iterdir()):
                        if p.name not in result and not p.is_symlink() and (p / 'SKILL.md').is_file():
                            print(f"  {p.name}: 仅磁盘存在，未入账")
                return 0
        elif args.cmd == "info":
            result = info(name)
            if not args.json:
                emit(result, False)
                for agent, state in result["links"].items():
                    print(f"  {agent}: {'OK' if state == 'ok' else state}")
                return 0
        elif args.cmd == "doctor":
            result = doctor(name)
        elif args.cmd == "update":
            result = update(name, args.apply)
        else:
            result = operate(name, getattr(args, "agents", "all"), args.cmd, args.apply)
    except ERRORS as exc:
        emit({"error": str(exc)}, args.json)
        return 2 if isinstance(exc, SelectorError) else 1
    emit(result, args.json)
    if args.cmd in ("list", "info"):
        return 0
    return int(not result["ok"]) if args.cmd == "doctor" else int(result.get("failed", False))


if __name__ == "__main__":
    raise SystemExit(main())
