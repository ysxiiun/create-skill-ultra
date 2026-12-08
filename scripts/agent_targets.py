#!/usr/bin/env python3
"""发现用户级端点并展开选择器，保留集合与具体授权之间的区别。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import os
import shutil
import stat
from dataclasses import dataclass, replace
from pathlib import Path

from qoder_paths import QODER_CLI_NAMES, qoder_config_dir
from registry_paths import (NAME_RE, canonical_disk_path, existing_ancestor_identities, path_identity,
                            physical_key, physically_within, registry_dir)


@dataclass(frozen=True)
class Target:

    """记录逻辑端点、物理目录及本次调用观测到的证据。

    @since 2026-12-08
    @author Easy Coding With Qoder
    """

    agent: str

    label: str

    parent: Path

    physical: Path

    location_key: tuple

    role: str

    cli_paths: tuple

    markers: tuple

    count: int

    eligible: bool

    reason: str

    mkdir: bool = False

    def report(self):
        """生成探测与同步共用的只读描述，不把目录证据标成 CLI。

        返回：可序列化的端点信息。
        """
        installed = bool(self.cli_paths or self.markers or self.eligible)
        status = "active" if installed and self.count else "installed-no-skills" if installed else "skipped"
        return {"id": self.agent, "agent": self.agent, "label": self.label, "parent": str(self.parent),
                "physical": str(self.physical), "role": self.role, "cli_paths": list(self.cli_paths),
                "skill_dirs": {str(self.parent): self.count}, "install_markers": list(map(str, self.markers)),
                "eligible": self.eligible, "reason": self.reason, "mkdir": self.mkdir, "status": status}


def discover_targets(scan_errors=None):
    """按当前环境发现已知端点；写操作不能忽略未能枚举的 profile。

    参数：scan_errors 为只读诊断可选的错误映射，不提供时传播发现错误。返回：包含缺席端和原因的 Target 列表。
    """
    home = Path.home()
    gemini = home / ".gemini"
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser().absolute()
    qoder = qoder_config_dir().absolute()
    result = []

    def add(key, label, parent, clis=(), markers=(), policy="standard"):
        """对一个已知位置采集证据并应用对应准入规则。

        参数：key 为 ID，label 为显示名，parent 为技能目录，clis/markers 为候选证据，policy 为准入类型。返回：无。
        """
        cli = tuple(p for c in clis if (p := shutil.which(c)))
        probe_error = None
        try:
            found = tuple(p for p in markers if p.is_file())
            present = parent.is_dir()
            count = sum(p.is_file() for p in parent.glob("*/SKILL.md")) if present else 0
            config_present = policy == "opencode" and parent.parent.is_dir()
        except OSError as exc:
            found, present, count, config_present, probe_error = (), False, 0, False, str(exc)
            if scan_errors is not None:
                scan_errors[key] = (parent, str(exc))
        create = False
        role = "read_only" if policy == "readonly" else "managed"
        ok = present and bool(cli or found or count)
        reason = "" if ok else "no CLI detected and no initialized skill directory" if present else "target skill parent does not exist"
        if policy == "claude" and not cli:
            ok, reason = False, "未发现 Claude 可执行文件；兼容目录不是 CLI 安装证据"
        elif policy == "native":
            ok, reason = present, "" if present else "target skill parent does not exist"
        elif policy == "opencode":
            ok = bool(cli and config_present and (present or not os.path.lexists(parent)))
            create = ok and not present
            reason = "" if ok else "需要 OpenCode CLI 与原生配置父目录，且 skills 可用"
        elif policy == "readonly":
            ok, reason = False, "迁移插件目录仅巡检"
        try:
            physical = canonical_disk_path(parent)
            location_key = physical_key(physical)
            if policy == "opencode" and any(physically_within(physical, home / folder) for folder in (".claude/skills", ".agents/skills")):
                role, ok, create, reason = "protected", False, False, "不代写 Claude 或共享兼容目录"
        except (OSError, RuntimeError) as exc:
            physical, location_key, probe_error = parent, ("unobservable", key), str(exc)
            if scan_errors is not None:
                scan_errors[key] = (parent, str(exc))
        if probe_error:
            ok, create, reason = False, False, f"无法观测端点：{probe_error}"
        if ok and present and not os.access(parent, os.W_OK | os.X_OK):
            ok, reason = False, "端点目录不可写"
        result.append(Target(key, label, parent, physical, location_key, role, cli, found, count, ok, reason, create))

    add("codex", "Codex", codex / "skills", ("codex",), (codex / "config.toml",))
    add("claude", "Claude Code", home / ".claude/skills", ("claude",), policy="claude")
    add("gemini", "Gemini", gemini / "skills", ("gemini",))
    add("qoder", "Qoder", qoder / "skills", QODER_CLI_NAMES, (qoder / "settings.json", qoder / "installation_id"))
    add("opencode", "OpenCode", home / ".config/opencode/skills", ("opencode",), policy="opencode")
    add("antigravity-global", "Antigravity 全局", gemini / "config/skills", policy="native")
    for key in ("antigravity", "antigravity-cli"):
        base = gemini / key
        add(key, key, base / "skills", (), (base / "installation_id",))
    configs = [("antigravity-global", gemini / "config")]
    profiles = home / ".t3/userdata/providers/antigravity"
    try:
        discovered = sorted(profiles.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        discovered = []
    except OSError as exc:
        if scan_errors is None:
            raise
        scan_errors["antigravity-t3"] = (profiles, str(exc))
        discovered = []
    for profile in discovered:
        config = profile / "config"
        key = "antigravity-t3@" + profile.name
        try:
            if config.is_dir():
                add(key, key, config / "skills", policy="native")
                configs.append((key, config))
        except OSError as exc:
            if scan_errors is None:
                raise
            scan_errors[key] = (config, str(exc))
    for key, config in configs:
        add(key + ":migrated", key + " 迁移插件", config / "plugins/migrated-settings/skills", policy="readonly")

    protected = [t.parent for t in result if t.role == "read_only"] + [registry_dir()]
    for i, target in enumerate(result):
        if target.role != "managed" or target.location_key[0] == "unobservable":
            continue
        try:
            overlap = any(physically_within(target.parent, p) or physically_within(p, target.parent) for p in protected)
        except (OSError, RuntimeError) as exc:
            result[i] = replace(target, role="protected", eligible=False, mkdir=False, reason=f"无法确认保护边界：{exc}")
            continue
        if overlap:
            result[i] = replace(target, role="protected", eligible=False, mkdir=False, reason="与只读目录或 registry 重叠")
    return result


def select_targets(raw, targets, *, cleanup=False):
    """展开选择并按物理目录去重，清理时 all 也检查旧全局端。

    参数：raw 为逗号选择器或空值，targets 为发现快照，cleanup 表示解除而非铺设。返回：(端点列表, 单具体授权)。
    """
    if raw is None:
        return [], False
    keys = [k.strip() for k in raw.split(",")]
    by_id = {t.agent: t for t in targets if t.role != "read_only"}
    profiles = [t for t in by_id.values() if t.agent.startswith("antigravity-t3@")]
    selected = []
    for key in keys:
        if key == "all":
            expanded = list(by_id.values())
            if not cleanup and by_id["antigravity-global"].eligible:
                expanded = [t for t in expanded if t.agent not in ("antigravity", "antigravity-cli")]
        elif key == "antigravity-t3":
            if not profiles:
                raise ValueError("未发现 T3 AGY profile")
            expanded = profiles
        elif key in by_id:
            expanded = [by_id[key]]
        elif key.startswith("antigravity-t3@"):
            raise ValueError(f"未发现完整 profile ID：{key}")
        else:
            raise SelectorError(f"未知或只读的端点选择器：{key}")
        selected.extend(expanded)
    unique = {}
    for t in selected:
        if t.location_key not in unique or (t.eligible and not unique[t.location_key].eligible):
            unique[t.location_key] = t
    return list(unique.values()), len(keys) == 1 and keys[0] in by_id


class SelectorError(ValueError):

    """区分非法选择器用法与合法但缺席的 profile。

    @since 2026-12-08
    @author Easy Coding With Qoder
    """


def readonly_index(targets):
    """沿目录别名扫描只读引用，以物理目录身份终止回环。

    参数：targets 为发现快照。返回：(按包名分组的引用, 无法判定的只读路径, registry 路径到枚举错误的映射)。
    """
    refs, uncertain, packages, registry_errors = {}, set(), {}, {}
    root = registry_dir()
    root_id, root_parents = None, set()
    try:
        root_id = path_identity(root)
        root_parents = existing_ancestor_identities(root)[0] - {root_id}
        for p in root.iterdir():
            if not NAME_RE.fullmatch(p.name) or len(p.name) > 64:
                continue
            try:
                st = p.lstat()
                if stat.S_ISDIR(st.st_mode) and (p / "SKILL.md").is_file():
                    packages[(st.st_dev, st.st_ino)] = p.name
            except OSError as exc:
                registry_errors[p] = str(exc)
    except FileNotFoundError as exc:
        if root_id is not None or root.is_symlink():
            registry_errors[root] = str(exc)
    except (OSError, RuntimeError) as exc:
        registry_errors[root] = str(exc)
    children = {}
    for t in targets:
        if t.role != "read_only":
            continue
        try:
            t.parent.lstat()
            guard = root_parents | (existing_ancestor_identities(t.parent)[0] - {path_identity(t.parent)})
        except (FileNotFoundError, NotADirectoryError):
            continue
        except (OSError, RuntimeError):
            uncertain.add((t.agent, str(t.parent)))
            continue

        pending = [(t.parent, frozenset())]
        while pending:
            path, branch = pending.pop()
            try:
                st = path.stat()
                inode = (st.st_dev, st.st_ino)
                is_link = path.is_symlink()
                if inode in packages:
                    refs.setdefault(packages[inode], set()).add((t.agent, str(path)))
                elif inode != root_id and (is_link or path == t.parent):
                    owners = existing_ancestor_identities(path)[0].intersection(packages)
                    for owner in owners:
                        refs.setdefault(packages[owner], set()).add((t.agent, str(path)))
                if not stat.S_ISDIR(st.st_mode) or inode in branch:
                    continue
                if is_link and inode in guard:
                    uncertain.add((t.agent, str(path)))
                    continue
                # 缓存的是目录清单，不是已报告路径；每条逻辑别名独立展开，只截断当前分支的环。
                if inode not in children:
                    children[inode] = sorted(os.listdir(path), reverse=True)
                ancestry = branch | {inode}
                pending.extend((path / child, ancestry) for child in children[inode])
            except (RuntimeError, OSError):
                uncertain.add((t.agent, str(path)))
    return refs, uncertain, registry_errors


def readonly_refs(package, targets):
    """只返回阻止本次删除的引用路径。

    参数：package 为受检包，targets 为发现快照。返回：排序后的只读路径。
    """
    refs, uncertain, registry_errors = readonly_index(targets)
    paths = {path for _, path in refs.get(package.name, ())}
    paths.update(f"{path}（无法安全判定）" for _, path in uncertain)
    paths.update(f"{path}（registry 索引不完整：{error}）" for path, error in registry_errors.items())
    return sorted(paths)
