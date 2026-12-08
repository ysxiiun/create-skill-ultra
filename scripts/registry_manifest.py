#!/usr/bin/env python3
"""安全读取 v1 账本；稳定文件锁串行化目录操作与单次原子提交。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import copy
import fcntl
import json
import math
import os
import shutil
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

from registry_paths import checked_name, manager_root

RUBY_LOAD = '''require "yaml"; require "json"
begin
  text = STDIN.read
  raise ArgumentError, "expected exactly one YAML document" unless Psych.parse_stream(text).children.size == 1
  value = YAML.safe_load(text, permitted_classes: [], permitted_symbols: [], aliases: true)
  raise ArgumentError, "empty YAML document" if value.nil?
  active = {}; count = 0
  walk = lambda do |v, depth|
    count += 1
    raise ArgumentError, "manifest too large" if count > 1000000 || depth > 100
    if v.is_a?(Hash) || v.is_a?(Array)
      raise ArgumentError, "cyclic alias" if active[v.object_id]
      active[v.object_id] = true
      if v.is_a?(Hash)
        v.each { |k, x| raise TypeError, "non-string key" unless k.is_a?(String); walk.call(x, depth+1) }
      else
        v.each { |x| walk.call(x, depth+1) }
      end
      active.delete(v.object_id)
    end
  end
  walk.call(value, 0); STDOUT.write(JSON.generate(value))
rescue StandardError => e
  warn "#{e.class}: #{e.message}"; exit 1
end'''


def ruby(code, text):
    """使用 Psych 处理账本并原样报告后端错误。

    参数：code 为固定 Ruby 程序，text 仅作为标准输入。返回：标准输出；失败抛出 ValueError。
    """
    if not shutil.which("ruby"):
        raise ValueError("缺少 YAML 后端：请安装 PyYAML 或 Ruby/Psych")
    result = subprocess.run(["ruby", "-e", code], input=text, text=True, capture_output=True, timeout=15)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Ruby/Psych 解析失败")
    return result.stdout


def detached(value):
    """展开普通 alias 为独立集合，拒绝环及不适合账本的数据类型。

    参数：value 为安全 YAML 解析器输出。返回：等值的独立标量、列表或映射树。
    """
    count = 0
    active = set()

    def visit(item):
        """只追踪当前祖先，保留非循环的共享引用语义。

        参数：item 为当前节点。返回：该节点的独立副本。
        """
        nonlocal count
        count += 1
        if count > 1000000 or len(active) > 100:
            raise ValueError("manifest 太大或层级太深")
        if isinstance(item, (list, dict)):
            if id(item) in active:
                raise ValueError("manifest 含循环 alias")
            active.add(id(item))
            if isinstance(item, dict):
                if not all(isinstance(k, str) for k in item):
                    raise ValueError("manifest 映射键必须是字符串")
                result = {k: visit(v) for k, v in item.items()}
            else:
                result = [visit(v) for v in item]
            active.remove(id(item))
            return result
        if isinstance(item, float) and not math.isfinite(item):
            raise ValueError("manifest 不支持非有限浮点数")
        if item is None or isinstance(item, (str, bool, int, float)):
            return item
        raise ValueError(f"不支持的 manifest 类型：{type(item).__name__}")

    return visit(value)


def load_yaml(text):
    """仅账本接受安全非循环 alias；不参与外部 skill 的 frontmatter 解析。

    参数：text 为 YAML 原文。返回：独立的数据树，语法或结构错误抛出 ValueError。
    """
    try:
        import yaml
    except ImportError:
        return json.loads(ruby(RUBY_LOAD, text))
    try:
        documents = yaml.safe_load_all(text)
        try:
            missing = object()
            value = next(documents, missing)
            if value is missing or value is None or next(documents, missing) is not missing:
                raise ValueError("manifest 必须且只能包含一份非空 YAML 文档")
            return detached(value)
        finally:
            documents.close()
    except yaml.YAMLError as exc:
        raise ValueError(str(exc)) from exc


def dump_yaml(data):
    """用标准 YAML 发射器编码独立集合，正确引用特殊字符且不生成 alias。

    参数：data 为待保存的数据树。返回：UTF-8 可编码的 YAML 文本。
    """
    data = detached(data)
    try:
        import yaml
    except ImportError:
        emitter = '''require "json"; require "yaml"
visitor = Psych::Visitors::YAMLTree.create
visitor.define_singleton_method(:visit_String) do |text|
  @emitter.scalar(text, nil, nil, false, true, Psych::Nodes::Scalar::DOUBLE_QUOTED)
end
visitor << JSON.parse(STDIN.read)
STDOUT.write(visitor.tree.yaml)'''
        return ruby(emitter, json.dumps(data, ensure_ascii=False, allow_nan=False))

    class QuotedStrings(yaml.SafeDumper):

        """仅改变字符串标量的引号风格，避免两种 YAML 解析器的隐式类型分歧。

        @since 2026-12-08
        @author Easy Coding With Qoder
        """

    QuotedStrings.add_representer(str, lambda dumper, value: dumper.represent_scalar("tag:yaml.org,2002:str", value, style='"'))
    return yaml.dump(data, Dumper=QuotedStrings, allow_unicode=True, sort_keys=False)


def load_manifest():
    """只读读取当前账本，缺失表示空库，坏账本不能视为空库。

    返回：保留未知字段且 synced_to 独立的 v1 映射；非法结构抛出 ValueError。
    """
    path = manager_root() / "manifest.yaml"
    if path.is_symlink():
        raise ValueError(f"manifest 不是实体文件：{path}")
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"version": 1, "skills": {}}
    data = load_yaml(text)
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1 or not isinstance(data.get("skills"), dict):
        raise ValueError("非法 v1 manifest：需要 version: 1 与 skills 映射")
    for name, entry in data["skills"].items():
        checked_name(name)
        if not isinstance(entry, dict):
            raise ValueError(f"非法 manifest 条目：{name}")
        targets = entry.get("synced_to")
        if targets is None:
            targets = []
        if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):
            raise ValueError(f"非法 synced_to：{name}")
        entry["synced_to"] = list(targets)
        for field in ("source", "source_type", "subdir"):
            if entry.get(field) is not None and not isinstance(entry[field], str):
                raise ValueError(f"非法 {field}：{name}")
    return data


def atomic_write(path, data, mode=0o600):
    """在目标同目录刷盘后替换，失败时保留原文件。

    参数：path 为目标，data 为原始字节，mode 为最终权限。返回：无。
    """
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".easy-write-", delete=False) as temp:
        staged = Path(temp.name)
        try:
            os.fchmod(temp.fileno(), mode)
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def save_manifest(data):
    """在持锁事务中备份已有 v1 原始字节，然后一次写回。

    参数：data 为已更新账本。返回：无；备份或保存失败让事务回滚。
    """
    root = manager_root()
    path, backup = root / "manifest.yaml", root / "manifest.v1.original.yaml"
    encoded = dump_yaml(data).encode()
    if path.exists() and not backup.exists():
        atomic_write(backup, path.read_bytes())
    atomic_write(path, encoded)


class Transaction:

    """记录本次文件变更的逆操作；按端点保存点回滚，强制中断留下只读诊断线索。

    @since 2026-12-08
    @author Easy Coding With Qoder
    """

    def __init__(self, label):
        """初始化锁内快照，拒绝踩过未处理的中断现场。

        参数：label 为操作说明。返回：无。
        """
        self.path = manager_root() / "pending-transaction.json"
        if self.path.exists():
            raise ValueError(f"存在未完成事务，请先运行 doctor 并核对恢复现场：{self.path}")
        self.data = load_manifest()
        self.before = copy.deepcopy(self.data)
        self.record = {"operation": label, "pid": os.getpid(), "steps": []}
        self.undo = []
        self.cleanup = []
        self.after_commit = []

    def note(self, action, *paths):
        """在可见变更前持久化路径，不把诊断文件当作删除授权。

        参数：action 为动作说明，paths 为相关源、目标和暂存位置。返回：无。
        """
        self.record["steps"].append([action, *map(str, paths)])
        atomic_write(self.path, json.dumps(self.record, ensure_ascii=False).encode())

    def rollback(self, offset=0):
        """按逆序执行撤销，仅在成功后丢弃该记录。

        参数：offset 为当前端点开始前的撤销栈长度。返回：无；撤销失败时保留日志与暂存。
        """
        while len(self.undo) > offset:
            self.undo[-1]()
            self.undo.pop()

    def stage(self, parent, check_path=None):
        """分配同卷暂存目录，提交或成功回滚后统一清理。

        参数：parent 为目标父目录，check_path 可在目录创建前校验实际候选位置并返回物理路径。返回：新建的私有暂存目录。
        """
        if check_path is None:
            directory = Path(tempfile.mkdtemp(prefix=".easy-stage-", dir=parent))
        else:
            directory = check_path(parent / (".easy-stage-" + uuid.uuid4().hex))
            directory.mkdir(mode=0o700)
        self.cleanup.append(lambda: shutil.rmtree(directory))
        self.note("scratch", directory)
        return directory


@contextmanager
def read_view():
    """只读打开已有稳定锁；共享锁保护整个巡检视图，不等待活跃写者。

    返回：上下文管理器，产出 locked、active 或 absent；空环境绝不创建锁。
    """
    try:
        lock = (manager_root() / "manager.lock").open("rb")
    except FileNotFoundError:
        yield "absent"
        return
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            yield "active"
            return
        yield "locked"


@contextmanager
def transaction(label):
    """稳定锁覆盖重读、磁盘变更、记账以及异常回滚；中断时不盲目重放路径。

    参数：label 为操作说明。返回：上下文管理器，产出 Transaction。
    """
    root = manager_root()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "manager.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tx = Transaction(label)
        try:
            yield tx
            if tx.before != tx.data:
                tx.note("commit", root / "manifest.yaml")
                save_manifest(tx.data)
        except BaseException:
            tx.rollback()
            for clean in reversed(tx.cleanup):
                clean()
            tx.path.unlink(missing_ok=True)
            raise
        for clean in reversed(tx.cleanup):
            clean()
        tx.path.unlink(missing_ok=True)
        for action in tx.after_commit:
            action()
