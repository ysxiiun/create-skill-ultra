#!/usr/bin/env python3
"""定义包名、仓库成员、链接归属与安装内容的共同边界。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
import os
import re
import shutil
import stat
import sys
import unicodedata
from pathlib import Path

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", re.ASCII)
IGNORED = shutil.ignore_patterns(".git", ".antigravitycli", ".easy-coding", "__pycache__", "*.pyc", ".DS_Store", "node_modules", ".pytest_cache", ".mypy_cache", ".ruff_cache")


def path_identity(path):
    """取得路径实际指向对象的卷与 inode，不用拼写相等代替同一性。

    参数：path 为待查询路径。返回：(设备号, inode)，不存在时为 None；权限错误向上传递。
    """
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    return st.st_dev, st.st_ino


def _existing_prefix(path):
    """沿物理路径定位最近已存在的祖先，保留尚未创建的路径段。

    参数：path 为已有或拟建路径。返回：(已存在路径, 文件身份, 原始相对尾部)。
    """
    prefix = Path(os.path.realpath(path))
    tail = []
    while (inode := path_identity(prefix)) is None:
        tail.append(prefix.name)
        prefix = prefix.parent
    return prefix, inode, tuple(reversed(tail))


def existing_ancestor_identities(path):
    """收集最近已有节点及其到文件系统根的物理身份，包括指向其他目录的链接链。

    参数：path 为实际或拟建目标。返回：(已有节点的身份集合, 尚不存在的相对路径段元组)。
    """
    prefix, inode, tail = _existing_prefix(path)
    ancestors = {inode}
    for parent in prefix.parents:
        st = parent.stat()
        ancestors.add((st.st_dev, st.st_ino))
    return ancestors, tail


def normalized_parts(prefix, parts):
    """只在确认为大小写不敏感的卷上归一化待比较的路径段。

    参数：prefix 为最近已有前缀，parts 为相对段。返回：用于比较的元组，不用于改写用户路径。
    """
    # Darwin 的 _PC_CASE_SENSITIVE 在系统头中为 11，但 CPython 未导出其名称。
    if parts and sys.platform == "darwin" and os.pathconf(prefix, 11) == 0:
        return tuple(unicodedata.normalize("NFD", p).casefold() for p in parts)
    return tuple(parts)


def physical_key(path):
    """为已有及待创建目录构造等价键，不使用全局的小写路径规则。

    参数：path 为待比较位置。返回：已有节点的 (设备号, inode)，或 (最近祖先身份, 规范尾部)。
    """
    prefix, inode, tail = _existing_prefix(path)
    return (inode, normalized_parts(prefix, tail)) if tail else inode


def physically_within(path, root):
    """以物理祖先身份判断相同或包含；缺失边界按最近所在卷的规则比较尾部。

    参数：path 为候选路径，root 为边界根。返回：候选等于或位于根内时为真。
    """
    base, root_id, root_tail = _existing_prefix(root)
    if not root_tail:
        return root_id in existing_ancestor_identities(path)[0]
    prefix, inode, tail = _existing_prefix(path)
    return inode == root_id and normalized_parts(prefix, tail[:len(root_tail)]) == normalized_parts(base, root_tail)


def canonical_disk_path(path):
    """从 Darwin 文件描述符取得真实拼写；未创建部分按原样附加，比较时用 physical_key。

    参数：path 为任意路径。返回：物理规范路径；没有 F_GETPATH 的系统使用 realpath。
    """
    prefix, _, tail = _existing_prefix(path)
    if sys.platform == "darwin" and hasattr(fcntl, "F_GETPATH"):
        try:
            fd = os.open(prefix, getattr(os, "O_EVTONLY", os.O_RDONLY) | os.O_NONBLOCK)
            try:
                buffer = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))
                prefix = Path(os.fsdecode(buffer.split(b"\0", 1)[0]))
            finally:
                os.close(fd)
        except OSError as exc:
            if exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS):
                raise
    return prefix.joinpath(*tail)


def checked_name(name: str) -> str:
    """验证单段包名，绝不修剪输入后再使用原始参数。

    参数：name 为声明名或命令输入。返回：合法的原名；非法时抛出 ValueError。
    """
    if not isinstance(name, str) or not 1 <= len(name) <= 64 or not NAME_RE.fullmatch(name):
        raise ValueError(f"非法 skill 名称：{name!r}（仅允许 1–64 位 ASCII 小写连字符名称）")
    return name


def manager_root() -> Path:
    """按当前 HOME 获取管理目录，而不创建目录。

    返回：管理根路径。
    """
    return Path.home() / ".easy-skills"


def registry_dir() -> Path:
    """返回公共实体包的父目录；不创建目录。

    返回：registry 的逻辑位置。
    """
    return manager_root() / "registry"


def package_path(name: str) -> Path:
    """仅认可直接实体子目录或尚不存在的名字，拒绝包根链接和普通文件。

    参数：name 为包名。返回：仓库直接子路径；异常包根抛出 ValueError。
    """
    name = checked_name(name)
    path = registry_dir() / name
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return path
    if not stat.S_ISDIR(mode):
        raise ValueError(f"registry 成员不是直接实体目录：{path}")
    return path


def is_in_registry(path: Path) -> bool:
    """识别直接实体成员，同时拒绝冒充外部来源的仓库内路径。

    参数：path 为独立同步的输入路径。返回：是否为直接成员；异常内部路径报错。
    """
    root = registry_dir()
    if physical_key(path.parent) == physical_key(root):
        return package_path(path.name).is_dir()
    if physically_within(path, root):
        raise ValueError(f"不是 registry 的直接子包：{path}")
    return False


def reject_overlap(source: Path, target: Path) -> None:
    """拒绝从仓库自身或包含暂存位置的祖先复制。

    参数：source 为实体来源，target 为发布路径。返回：无；重叠时抛出 ValueError。
    """
    if physically_within(source, registry_dir()) or physically_within(target, source) or physically_within(source, target):
        raise ValueError(f"来源与 registry 重叠：{source}；请从外部可信来源重装")


def link_state(path: Path, package: Path) -> str:
    """只解析链接文本的父目录，不跟随末段的第二个链接来授权删除。

    参数：path 为端点条目，package 为已检查的直接成员路径。返回：ok/broken/external/entity/missing。
    """
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return "missing"
    if not stat.S_ISLNK(mode):
        return "entity"
    raw = path.parent / os.readlink(path)
    try:
        # 末段是另一个链接时，即便最终 inode 相同也绝不授予解除权限。
        same_parent = physical_key(raw.parent) == physical_key(package.parent)
        owned = same_parent and (raw.name == package.name or (
            not raw.is_symlink() and physical_key(raw) == physical_key(package)))
    except (PermissionError, NotADirectoryError):
        raise
    except (RuntimeError, OSError):
        owned = False
    if not owned:
        return "external"
    return "ok" if not package.is_symlink() and package.is_dir() and (package / "SKILL.md").is_file() else "broken"


def package_digest(root: Path) -> str:
    """按相对路径、类型、执行位、文件字节和链接文本摘要，不纳入时间戳。

    参数：root 为源或已暂存的包。返回：SHA-256；不安全或无法复制的条目会抛错并携带路径。
    """
    root = canonical_disk_path(root.resolve(strict=True))
    digest = hashlib.sha256()
    graph = {}
    for directory, dirs, files in os.walk(root, onerror=_raise_io):
        base = Path(directory)
        ignored = IGNORED(directory, dirs + files)
        dirs[:] = sorted(set(dirs) - ignored)
        graph[base] = []
        for name in sorted((set(dirs) | set(files)) - ignored):
            path = base / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                text = os.readlink(path)
                try:
                    end = canonical_disk_path(path.resolve(strict=True))
                except (OSError, RuntimeError) as exc:
                    raise ValueError(f"无效包内链接：{path}: {exc}") from exc
                if os.path.isabs(text) or not end.is_relative_to(root) or IGNORED('', end.relative_to(root).parts):
                    raise ValueError(f"包内链接越界或指向忽略项：{path} -> {text}")
                payload = b"L" + os.fsencode(text)
                if end.is_dir():
                    graph[base].append(end)
            elif stat.S_ISDIR(mode):
                graph[base].append(path)
                payload = b"D"
            elif stat.S_ISREG(mode):
                content = hashlib.sha256()
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1 << 20), b""):
                        content.update(block)
                payload = b"F" + bytes([mode & 0o111]) + content.digest()
            else:
                raise ValueError(f"不支持的包内文件类型：{path}")
            digest.update(os.fsencode(path.relative_to(root)) + b"\0" + payload + b"\0")

    visited, active = set(), set()

    def visit(node):
        """检查目录链接加入的环，不重复遍历共享子图。

        参数：node 为物理目录。返回：无；发现环时抛出 ValueError。
        """
        if node in active:
            raise ValueError(f"包内目录链接循环：{node}")
        if node not in visited:
            active.add(node)
            for child in graph[node]:
                visit(child)
            active.remove(node)
            visited.add(node)

    visit(root)
    return digest.hexdigest()


def _raise_io(error):
    """禁止 os.walk 静默遗漏不可读的包内容。

    参数：error 为遍历错误。返回：不返回，向调用方报告原始异常。
    """
    raise error
