#!/usr/bin/env python3
"""管理同卷包交换、按物理目标隔离的归档，以及可回滚的端点替换。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath

from agent_targets import discover_targets
from registry_paths import (IGNORED, canonical_disk_path, normalized_parts, package_digest, package_path,
                            manager_root, physically_within, registry_dir, reject_overlap)
from validate_skill_package import validate


def default_backup_root():
    """沿用新旧两个环境覆盖项的优先级。

    返回：本次操作使用的归档根。
    """
    return Path(os.environ.get("EASY_SKILLS_MANAGER_BACKUP_DIR") or os.environ.get("CREATE_SKILL_ULTRA_BACKUP_DIR") or "~/.cache/easy-skills-manager/backups").expanduser().absolute()


def exchange(first, second):
    """调用系统的同卷原子目录交换；不使用先删再复制的降级路径。

    参数：first、second 为两个同时存在的同卷目录。返回：无；平台或文件系统不支持时抛出 OSError。
    """
    libc = ctypes.CDLL(None, use_errno=True)
    symbol = {"darwin": "renameatx_np", "linux": "renameat2"}.get(sys.platform)
    fn = getattr(libc, symbol, None) if symbol else None
    if not fn:
        raise OSError("当前平台不支持原子目录交换；已保留旧包")
    at_cwd = -2 if sys.platform == "darwin" else -100
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    if fn(at_cwd, os.fsencode(first), at_cwd, os.fsencode(second), 2) != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"原子目录交换失败：{os.strerror(err)}", str(second))


def identity(path):
    """标识父目录的物理位置，不跟随被备份的末段链接。

    参数：path 为目标条目。返回：完整的物理身份字符串。
    """
    parent = canonical_disk_path(path.parent)
    # 缺席端点也会参与恢复计划；只对实际所在卷查询其大小写规则。
    existing = next(p for p in (parent, *parent.parents) if p.exists())
    name, = normalized_parts(existing, (path.name,))
    return str(parent / name)


def backup_prefix(kind, path):
    """构造归档命名空间，区分仓库、端点和不同物理位置。

    参数：kind 为 registry/agent，path 为目标条目。返回：唯一身份前缀。
    """
    location = identity(path)
    digest = hashlib.sha256(os.fsencode(location)).hexdigest()
    return f"{kind}-{Path(location).name}-{digest}-"


def checked_write_path(path, targets, purpose):
    """校验实际写入位置，包括经别名到达的目录和尚未创建的路径段。

    参数：path 为拟写路径，targets 为已发现端点，purpose 为错误中的用途。返回：可写物理路径；落入只读插件树时抛出 ValueError。
    """
    physical = canonical_disk_path(path)
    for endpoint in targets:
        if endpoint.role == "read_only" and physically_within(physical, endpoint.parent):
            raise ValueError(f"{purpose}位于只读迁移插件内：{path} -> {physical}")
    return physical


def checked_backup_root(root, targets):
    """在创建归档之前检查备份位置。

    参数：root 为备份根，targets 为已发现端点。返回：允许写入的物理目录。
    """
    return checked_write_path(root, targets, "备份目录")


def checked_registry_destination(targets, package=None):
    """先保护锁和账本所在目录，再检查实体仓库及已知发布目标。

    参数：targets 为端点快照，package 为已知包路径或 None。返回：无；任一位置位于只读树内即拒绝。
    """
    checked_write_path(manager_root(), targets, "registry 事务目录")
    checked_write_path(registry_dir(), targets, "registry 发布目录")
    if package is not None:
        checked_write_path(package, targets, "registry 发布目标")


def backup_existing(tx, kind, path, root):
    """先完整生成归档再发布，不覆盖同名旧备份；顶层链接仅存链接文本。

    参数：tx 为当前事务，kind 为目标类型，path 为条目，root 为备份根。返回：新归档路径。
    """
    root = checked_backup_root(root, discover_targets())
    if not path.is_symlink() and physically_within(root, path):
        raise ValueError(f"备份目录不能位于目标内部：{root}")
    root.mkdir(parents=True, exist_ok=True)
    prefix = backup_prefix(kind, path)
    archive = root / (prefix + f"{time.time_ns():020d}.tar.gz")
    headers = {"easy.kind": kind, "easy.target": identity(path)}
    with tempfile.NamedTemporaryFile(dir=root, prefix=".backup-", delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            with tarfile.open(fileobj=tmp, mode="w:gz", pax_headers=headers, dereference=False) as tar:
                tar.add(path, arcname=path.name)
            tmp.flush()
            os.fsync(tmp.fileno())
            tx.note("backup", path, archive)
            os.replace(staged, archive)
        finally:
            staged.unlink(missing_ok=True)
    tx.undo.append(archive.unlink)
    return archive


def last_backup(path, root):
    """只匹配当前端点身份；兼容旧逻辑路径哈希，不猜测无身份的归档。

    参数：path 为端点条目，root 为备份根。返回：(归档路径或 None, 是否为旧格式)。
    """
    location = identity(path)
    prefix = backup_prefix("agent", path)
    old_text = str(path.parent.resolve() / path.name)
    old_prefix = f"agent-{path.name}-{hashlib.sha256(os.fsencode(old_text)).hexdigest()}-"
    files = sorted(root.glob(f"agent-{Path(location).name}-*.tar.gz"), key=lambda p: p.name.rsplit("-", 1)[-1], reverse=True)
    for archive in files:
        if archive.name.startswith((prefix, old_prefix)):
            return archive, False
        # 旧归档的拼写可能与本次及内核规范名都不同；须同时验证旧哈希与内嵌端点身份。
        if archive.is_symlink() or not archive.is_file():
            continue
        try:
            with tarfile.open(archive, "r:gz") as tar:
                text = tar.pax_headers.get("easy.target", "")
                candidate = Path(text)
                digest = hashlib.sha256(os.fsencode(text)).hexdigest()
                if (tar.pax_headers.get("easy.kind") == "agent" and candidate.is_absolute()
                        and archive.name.startswith(f"agent-{candidate.name}-{digest}-") and identity(candidate) == location):
                    return archive, False
        except (OSError, EOFError, ValueError, tarfile.TarError):
            continue
    for spelling in (str(path), old_text, location):
        digest = hashlib.sha256(os.fsencode(spelling)).hexdigest()[:12]
        old = root / f"pre-symlink-{path.name}-{digest}.tar.gz"
        if old.is_file():
            return old, True
    if any(root.glob(f"pre-install-{path.name}-*.tar.gz")):
        raise ValueError(f"旧 pre-install 归档无端点身份，需要人工归属：{path}")
    return None, False


def extract_backup(archive, path, legacy, stage):
    """先校验整张归档目录表，再只向私有目录提取；不沿归档链接写文件。

    参数：archive 为归档，path 为端点，legacy 为旧哈希格式，stage 为私有暂存根或 None（只校验）。返回：无。
    """
    if archive.is_symlink() or not archive.is_file():
        raise ValueError(f"备份不是实体文件：{archive}")
    with tarfile.open(archive, "r:gz") as tar:
        if not legacy:
            recorded = Path(tar.pax_headers.get("easy.target", ""))
            if tar.pax_headers.get("easy.kind") != "agent" or not recorded.is_absolute() or identity(recorded) != identity(path):
                raise ValueError(f"归档身份与目标不符：{archive}")
        entries = {}
        for item in tar.getmembers():
            p = PurePosixPath(item.name)
            if not p.parts or p.parts[0] != path.name or ".." in p.parts or p in entries or not (item.isdir() or item.isreg() or item.issym() or item.islnk()):
                raise ValueError(f"不安全的归档条目：{item.name}")
            entries[p] = item
        top = PurePosixPath(path.name)
        if top not in entries or (legacy and not entries[top].isdir()):
            raise ValueError(f"归档根不符：{path.name}")
        for p, item in entries.items():
            if any(parent not in entries or not entries[parent].isdir() for parent in p.parents if parent.parts):
                raise ValueError(f"归档路径经非目录或缺失父项：{p}")
            if item.issym() and p != top:
                dest = PurePosixPath(os.path.normpath(str(p.parent / item.linkname)))
                if not dest.is_relative_to(top) or os.path.isabs(item.linkname):
                    raise ValueError(f"归档内链接越界：{p}")
            if item.islnk():
                dest = PurePosixPath(item.linkname)
                if dest not in entries or not entries[dest].isreg():
                    raise ValueError(f"归档硬链接无有效文件：{p}")
        if stage is None:
            return
        stage = canonical_disk_path(stage.resolve(strict=True))
        for p, item in sorted(entries.items(), key=lambda pair: len(pair[0].parts)):
            dest = stage / p
            if item.isdir():
                dest.mkdir()
            elif item.isreg():
                with tar.extractfile(item) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
                dest.chmod(item.mode & 0o777)
        for p, item in entries.items():
            if item.islnk():
                os.link(stage / item.linkname, stage / p)
            elif item.issym():
                (stage / p).symlink_to(item.linkname)
        # 内嵌链接串联后也不得离开归档根，只有独立顶层链接允许恢复原始外部文本。
        for p, item in entries.items():
            if item.issym() and p != top and not physically_within(stage / p, stage / top):
                raise ValueError(f"归档内链接链越界：{p}")
        for p, item in sorted(entries.items(), key=lambda pair: -len(pair[0].parts)):
            if item.isdir():
                (stage / p).chmod(item.mode & 0o777)


def displace(tx, path, guard):
    """把现存目标移到同卷私有位置，移动前最后一次检查身份与归属。

    参数：tx 为事务，path 为已检查的条目，guard 为锁内复核条件。返回：无；漂移时保留现场。
    """
    old = tx.stage(path.parent) / "original"
    tx.note("move", path, old)
    if not guard():
        raise ValueError(f"移动前目标归属已改变：{path}")
    path.rename(old)
    tx.undo.append(lambda: old.rename(path))


def publish(tx, source, target, backup_root, targets=None):
    """在持锁的可写位置暂存、校验并原子发布，忽略内容不变的更新。

    参数：tx 为事务，source 为已验证来源，target 为仓库目标，backup_root 为归档根，targets 为锁内发现快照或 None。返回：内容是否改变。
    """
    targets = discover_targets() if targets is None else targets
    checked_registry_destination(targets, target)
    package_path(target.name)
    reject_overlap(source, target)
    digest = package_digest(source)
    if target.exists() and package_digest(target) == digest:
        return False
    parent = checked_write_path(target.parent, targets, "registry 暂存父目录")
    parent.mkdir(parents=True, exist_ok=True)

    def check_stage(path):
        """在暂存目录创建和包复制之前检查实际路径。

        参数：path 为拟用位置。返回：已验证的物理路径。
        """
        return checked_write_path(path, targets, "registry 暂存位置")

    stage = tx.stage(parent, check_path=check_stage)
    staged = check_stage(stage / target.name)
    tx.note("stage", source, staged, target)
    shutil.copytree(source, staged, symlinks=True, ignore=IGNORED)
    result = validate(staged)
    if result["failures"] or package_digest(staged) != digest:
        raise ValueError(f"暂存包校验失败：{staged}: {result['failures']}")
    replacing = target.exists()
    if replacing:
        backup_existing(tx, "registry", target, backup_root)
    checked_registry_destination(targets, target)
    check_stage(staged)
    if replacing:
        tx.note("exchange", staged, target)
        exchange(staged, target)
        tx.undo.append(lambda: exchange(staged, target))
    else:
        tx.note("publish", staged, target)
        staged.rename(target)
        tx.undo.append(lambda: target.rename(staged))
    return True
