"""通过真实 CLI、进程和文件系统验证 v1 兼容、安全边界与事务发布。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from isolated import IsolatedCase, SCRIPTS
import install_skill
import package_store
import registry_manifest as ledger
import sync_to_agents
from manage_registry import doctor
from skill_operations import operate


class RegistryTransactionTests(IsolatedCase):

    """检查真实同卷交换、进程并发、只读预览、校验失败和可恢复结果。

    @since 2026-12-08
    @author Easy Coding With Qoder
    """

    def setUp(self):
        """建立独立本地来源；默认不创建公共仓库。

        返回：无。
        """
        super().setUp()
        self.src = self.make_skill(self.root / "source/demo")
        self.pkg = self.registry / "demo"

    def install(self, agents=None):
        """通过真实安装入口发布样例包。

        参数：agents 为可选端点选择器。返回：JSON 报告。
        """
        extra = ["--agents", agents] if agents else []
        return self.command("install_skill", self.src, "--apply", *extra)

    def test_names_and_root_symlinks_rejected_before_io(self):
        """非法名、异常直接成员和嵌套路径不赋予读写或删除权限。

        返回：无。
        """
        self.install()
        before = self.manifest.read_bytes()
        outside = self.make_skill(self.root / "outside")
        (self.registry / "alias").symlink_to(outside)
        (self.registry / "absent-link").symlink_to(self.root / "absent")
        for bad in ("two/parts", "..", str(outside), "abc\n", "-a", "a--b", "a-", "a" * 65, "测试", "alias", "absent-link"):
            for cmd in ("info", "update", "remove", "sync", "unsync", "doctor"):
                flags = ["--apply"] if cmd not in ("info", "doctor") else []
                # 用 -- 分隔参数，确保断言针对名称语法而非 argparse 开关。
                self.run_cli("manage_registry", "--json", cmd, *flags, "--", bad, code=1)
        self.assertTrue((outside / "SKILL.md").is_file())
        self.assertTrue((self.pkg / "SKILL.md").is_file())
        self.assertEqual(before, self.manifest.read_bytes())
        nested = self.make_skill(self.pkg / "nested")
        self.command("sync_to_agents", nested, "--apply", code=1)
        self.command("sync_to_agents", self.registry / "alias", "--apply", code=1)
        with patch("registry_paths.registry_dir", side_effect=AssertionError("名称验证前不可访问仓库")):
            with self.assertRaises(ValueError):
                operate("bad/name", "all", "remove", True)

    def test_legacy_alias_null_backup_and_cross_backend(self):
        """两个独立解释器互读对方写回的 YAML，原始字节只备份一次。

        返回：无。
        """
        self.make_skill(self.pkg)
        self.make_skill(self.parent / "existing")
        raw = ('version: 1\nextra: {empty: {}, list: []}\nskills:\n'
               '  demo: {synced_to: &same [], extra: "路径: \\\\ \\"quoted\\"\\n下一行"}\n'
               '  other: {synced_to: *same}\n  third: {synced_to: null}\n  fourth: {}\n')
        self.manifest.write_bytes(raw.encode())
        ruby_python = "/opt/homebrew/bin/python3" if Path("/opt/homebrew/bin/python3").exists() else shutil.which("python3")
        py_yaml = "/usr/local/bin/python3"
        for python in (ruby_python, py_yaml):
            result = self.command("manage_registry", "list", python=python)
            self.assertEqual(result["demo"]["extra"], '路径: \\ "quoted"\n下一行')
            self.assertEqual(result["third"]["synced_to"], [])
            self.assertEqual(self.manifest.read_bytes(), raw.encode())
            self.assertFalse((self.manifest.parent / "manager.lock").exists())
        data = ledger.load_manifest()
        data["skills"]["demo"]["synced_to"].append("private")
        self.assertEqual(data["skills"]["other"]["synced_to"], [])
        self.command("manage_registry", "sync", "demo", "--agents", "qoder", "--apply", python=ruby_python)
        backup = self.manifest.parent / "manifest.v1.original.yaml"
        self.assertEqual(backup.read_bytes(), raw.encode())
        for token in ("&same", "*same", "&id", "*id"):
            self.assertNotIn(token, self.manifest.read_text())
        self.assertEqual(self.command("manage_registry", "list", python=py_yaml), self.command("manage_registry", "list", python=ruby_python))
        self.command("manage_registry", "unsync", "demo", "--apply", python=py_yaml)
        self.assertEqual(self.command("manage_registry", "list", python=ruby_python), self.command("manage_registry", "list", python=py_yaml))
        self.assertEqual(ledger.load_manifest()["extra"], {"empty": {}, "list": []})
        self.assertEqual(backup.read_bytes(), raw.encode())

    def test_cross_backend_strict_scalar_types_and_document_count(self):
        """每个后端都写入后由两个后端读取，比较真实类型，并拒绝空流或多文档。

        返回：无；失败写入须保留磁盘原字节。
        """
        self.make_skill(self.pkg)
        self.make_skill(self.parent / "existing")
        interpreters = ("/opt/homebrew/bin/python3", "/usr/local/bin/python3")
        values = ["1,000", "true", "on", "yes", "null", "001", "1e3", "", "a: b", True, False, None, 1000, 1.5, 1e-20]
        initial = ('version: 1\nskills:\n  demo:\n    synced_to: []\n    "1,000":\n'
                   '      "on": ["1,000", "true", "on", "yes", "null", "001", "1e3", "", "a: b", true, false, null, 1000, 1.5, 1.0e-20]\n')
        for writer in interpreters:
            self.manifest.write_text(initial)
            self.command("manage_registry", "sync", "demo", "--agents", "qoder", "--apply", python=writer)
            encoded = self.manifest.read_text()
            self.assertIn('"1,000"', encoded)
            self.assertNotRegex(encoded, r"[&*]id\d+")
            for reader in interpreters:
                actual = self.command("manage_registry", "list", python=reader)["demo"]["1,000"]["on"]
                self.assertEqual(actual, values)
                self.assertEqual(list(map(type, actual)), list(map(type, values)))
            for raw in (b"", b"# no documents\n", b"---\n", b"version: 1\nskills: {}\n---\nversion: 1\nskills: {}\n"):
                self.manifest.write_bytes(raw)
                self.command("manage_registry", "sync", "demo", "--agents", "qoder", "--apply", code=1, python=writer)
                self.assertEqual(self.manifest.read_bytes(), raw)

    def test_bad_manifest_and_strict_frontmatter(self):
        """坏 YAML、循环 alias、非法结构不覆盖；外部 frontmatter 不获得 alias 豁免。

        返回：无。
        """
        self.make_skill(self.pkg)
        for raw in ("version: [", "version: 1\nskills: &cycle {demo: *cycle}\n", "[]", "version: 1\nskills: []", "version: 1\nskills: {demo: {synced_to: false}}"):
            self.manifest.write_text(raw)
            self.command("manage_registry", "sync", "demo", "--apply", code=1)
            self.assertEqual(self.manifest.read_text(), raw)
            self.assertFalse((self.manifest.parent / "manifest.v1.original.yaml").exists())
        with patch.dict(sys.modules, {"yaml": None}), self.assertRaisesRegex(ValueError, "Psych::"):
            ledger.load_yaml("version: [")
        (self.src / "SKILL.md").write_text("---\nname: &n demo\ndescription: *n\n---\n")
        self.assertEqual(self.command("validate_skill_package", self.src, code=1)["status"], "fail")

    def test_json_order_empty_and_disk_only(self):
        """前后置 JSON 开关均输出一个对象，磁盘独有详情也使用 JSON。

        返回：无。
        """
        self.assertEqual(self.command("manage_registry", "list"), {})
        self.assertEqual(json.loads(self.run_cli("manage_registry", "--json", "list")), {})
        self.assertFalse(self.registry.parent.exists())
        self.make_skill(self.pkg)
        row = self.command("manage_registry", "info", "demo")
        self.assertFalse(row["in_manifest"])
        self.assertTrue(row["exists_on_disk"])
        self.assertEqual(self.command("manage_registry", "list"), {})
        self.command("sync_to_agents", self.pkg, "--agents", "not-an-agent", code=2)
        self.assertIn("error", self.command("manage_registry", "not-a-command", code=2))

    def test_preview_never_allocates_or_fetches(self):
        """用调用计数和前后目录快照证明预览不创建暂存、锁、配置或链接。

        返回：无。
        """
        script = self.cli("source-script")
        self.cli("opencode")
        (self.home / ".config/opencode").mkdir(parents=True)
        before = set(self.root.rglob("*"))
        with ExitStack() as stack:
            mocks = [stack.enter_context(patch(target, side_effect=AssertionError(target))) for target in
                     ("install_skill.tempfile.TemporaryDirectory", "install_skill.fetch_from_github", "install_skill.fetch_from_script")]
            for kind, src in (("local", str(self.src)), ("github", "owner/repo"), ("script", "test")):
                report = install_skill.install(src, kind, str(script) if kind == "script" else None, "", "all", False)
                self.assertEqual(report["profile"]["status"], "planned")
                if kind != "local":
                    self.assertEqual(report["validation"]["status"], "pending")
            self.assertEqual([m.call_count for m in mocks], [0, 0, 0])
        self.command("sync_to_agents", self.src, "--agents", "opencode")
        self.assertEqual(before, set(self.root.rglob("*")))
        self.make_skill(self.src, "mismatch")
        self.command("sync_to_agents", self.src, code=1)
        self.assertFalse(self.registry.parent.exists())

    def test_offline_github_root_subdir_and_update(self):
        """通过本地 Git URL 映射执行真实浅克隆，复用子路径并拒绝无效选择。

        返回：无。
        """
        md = (self.src / "SKILL.md").read_text()
        repo = self.git_fixture({"SKILL.md": md, "marker": "root"})
        report = self.command("install_skill", repo, "--apply")
        self.assertEqual(report["skill_name"], "demo")
        self.assertEqual((self.pkg / "marker").read_text(), "root")
        (self.root / "bare.git").rename(self.root / "first.git")
        self.git_fixture({"packages/one/SKILL.md": md, "packages/one/marker": "sub", "two/SKILL.md": md.replace("demo", "other")})
        for flags in ([], ["--subdir", "../invalid"], ["--subdir", str(self.src)], ["--subdir", "missing"]):
            self.command("install_skill", repo, *flags, "--apply", code=1)
            self.assertEqual((self.pkg / "marker").read_text(), "root")
        self.command("install_skill", repo, "--subdir", "packages/one", "--apply")
        self.assertEqual(self.command("manage_registry", "list")["demo"]["subdir"], "packages/one")
        self.command("manage_registry", "update", "demo", "--apply")
        self.assertEqual((self.pkg / "marker").read_text(), "sub")
        (self.root / "bare.git").rename(self.root / "second.git")
        self.git_fixture({"packages/one/SKILL.md": md.replace("demo", "renamed")})
        before = self.manifest.read_bytes()
        self.command("manage_registry", "update", "demo", "--apply", code=1)
        self.assertEqual(before, self.manifest.read_bytes())
        self.assertFalse((self.registry / "renamed").exists())

    def test_script_zero_one_many_local_name_validation(self):
        """脚本仅允许一个包；合成目录按声明名，而普通目录仍严格同名。

        返回：无。
        """
        script = self.bin / "producer"
        script.touch(mode=0o755)
        for n, expected in ((0, 1), (2, 1), (1, 0)):
            script.write_text("#!" + sys.executable + "\nimport os, pathlib\n" +
                              f"for i in range({n}):\n p=pathlib.Path(os.environ['SKILL_OUTPUT_DIR'])/str(i); p.mkdir(); (p/'SKILL.md').write_bytes(pathlib.Path({str(self.src / 'SKILL.md')!r}).read_bytes())\n")
            self.command("install_skill", "generator", "--source-type", "script", "--script", script, "--apply", code=expected)
            self.assertEqual(self.pkg.exists(), n == 1)
        report = self.command("manage_registry", "doctor", "demo")
        self.assertIn("not_comparable", [r["code"] for r in report["findings"]])
        before = self.manifest.read_bytes()
        self.make_skill(self.src, "not-demo")
        self.command("install_skill", self.src, "--apply", code=1)
        self.assertEqual(before, self.manifest.read_bytes())

    def test_filtered_links_and_overlap(self):
        """忽略运行时元数据，但非忽略区的坏链、外指、循环和自引用在发布前拒绝。

        返回：无。
        """
        for name in (".antigravitycli", ".easy-coding", "__pycache__", "node_modules"):
            (self.src / name).mkdir()
            (self.src / name / "dangling").symlink_to("missing")
        (self.src / "valid").symlink_to("SKILL.md")
        self.install()
        self.assertEqual(os.readlink(self.pkg / "valid"), "SKILL.md")
        self.assertFalse((self.pkg / ".antigravitycli").exists())
        self.assertTrue((self.src / ".antigravitycli/dangling").is_symlink())
        before = self.manifest.read_bytes()
        for text in (str(self.root), "missing", "bad", "."):
            (self.src / "bad").symlink_to(text)
            self.command("install_skill", self.src, "--apply", code=1)
            (self.src / "bad").unlink()
        self.command("install_skill", self.pkg, "--apply", code=1)
        self.assertEqual(before, self.manifest.read_bytes())
        self.assertTrue((self.pkg / "SKILL.md").is_file())

    def test_filesystem_really_swaps_two_nonempty_directories(self):
        """实际调用系统原子交换，两个非空目录的 inode、文件内容须交叉互换。

        返回：无；不模拟系统调用，不跳过平台不支持的情况。
        """
        left, right = self.root / "left", self.root / "right"
        for p in (left, right):
            p.mkdir()
            (p / p.name).write_text(p.name)
        a, b = left.stat(), right.stat()
        self.assertEqual(a.st_dev, b.st_dev)
        package_store.exchange(left, right)
        self.assertEqual((left.stat().st_ino, right.stat().st_ino), (b.st_ino, a.st_ino))
        self.assertEqual(((left / "right").read_text(), (right / "left").read_text()), ("right", "left"))

    def test_real_exchange_and_failure_rollbacks(self):
        """在同卷非空实体目录间真实交换；失败注入后核对旧 inode、包内容和账本字节。

        返回：无。
        """
        (self.src / "content").write_text("old")
        self.install()
        inode = self.pkg.stat().st_ino
        (self.src / "content").write_text("new")
        self.install()
        self.assertNotEqual(inode, self.pkg.stat().st_ino)
        self.assertEqual((self.pkg / "content").read_text(), "new")
        inode, before = self.pkg.stat().st_ino, self.manifest.read_bytes()
        (self.src / "content").write_text("uncommitted")
        self.make_skill(self.parent / "existing")
        for target, error in (("package_store.shutil.copytree", OSError("copy")), ("package_store.validate", ValueError("staged invalid")),
                              ("package_store.exchange", OSError("filesystem does not support exchange")), ("registry_manifest.save_manifest", OSError("commit"))):
            with self.subTest(target=target), patch(target, side_effect=error), self.assertRaises(type(error)):
                install_skill.install(str(self.src), "local", None, "", "qoder", True)
            self.assertEqual(self.pkg.stat().st_ino, inode)
            self.assertEqual((self.pkg / "content").read_text(), "new")
            self.assertEqual(self.manifest.read_bytes(), before)
            self.assertFalse((self.parent / "demo").is_symlink())
            self.assertFalse((self.manifest.parent / "pending-transaction.json").exists())

    def test_account_preserves_valid_endpoints_unknown_fields_and_timestamps(self):
        """漏记正确链接会入账；重装与更新不抹未选中的有效端点和扩展字段。

        返回：无。
        """
        self.make_skill(self.parent / "existing")
        codex = self.home / ".codex/skills"
        self.make_skill(codex / "existing")
        self.install("qoder")
        record = ledger.load_manifest()
        row = record["skills"]["demo"]
        first, updated = row["installed_at"], row["updated_at"]
        row.update(custom={"remarks": ["保留"]}, synced_to=[])
        self.manifest.write_text(ledger.dump_yaml(record))
        self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--apply")
        self.install("codex")
        row = ledger.load_manifest()["skills"]["demo"]
        self.assertEqual((row["installed_at"], row["updated_at"]), (first, updated))
        self.assertEqual(row["synced_to"], ["codex", "qoder"])
        (self.src / "new").touch()
        self.command("manage_registry", "update", "demo", "--apply")
        row = ledger.load_manifest()["skills"]["demo"]
        self.assertEqual((row["custom"], row["installed_at"], row["synced_to"]), ({"remarks": ["保留"]}, first, ["codex", "qoder"]))
        self.assertNotEqual(row["updated_at"], updated)
        old = self.make_skill(self.registry / "legacy")
        self.command("manage_registry", "sync", "legacy", "--agents", "qoder", "--apply")
        row = ledger.load_manifest()["skills"]["legacy"]
        self.assertEqual((row["source_type"], row["source"]), ("unknown", None))
        self.command("manage_registry", "update", "legacy", "--apply", code=1)
        data = ledger.load_manifest()
        data["skills"]["legacy"].update(source_type="local", source=str(old))
        self.manifest.write_text(ledger.dump_yaml(data))
        self.command("manage_registry", "update", "legacy", "--apply", code=1)

    def test_concurrent_processes_and_partial_endpoint_failure(self):
        """不同包与同包不同端点不丢账；单端 I/O 失败不能抹已成功端。

        返回：无。
        """
        other = self.make_skill(self.root / "other")
        self.make_skill(self.parent / "existing")
        self.make_skill(self.home / ".codex/skills/existing")
        def parallel(args):
            """启动并等待两个独立命令，共享同一临时账本。

            参数：args 为脚本及参数列表。返回：无，断言每个进程的可观察退出码。
            """
            procs = [subprocess.Popen([sys.executable, "-B", str(SCRIPTS / script), *map(str, flags)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for script, flags in args]
            for proc in procs:
                output = proc.communicate(timeout=40)
                self.assertEqual(proc.returncode, 0, output)
        parallel([("install_skill.py", [p, "--apply"]) for p in (self.src, other)])
        self.assertEqual(set(ledger.load_manifest()["skills"]), {"demo", "other"})
        parallel([("manage_registry.py", ["sync", "demo", "--agents", agent, "--apply"]) for agent in ("codex", "qoder")])
        self.assertEqual(ledger.load_manifest()["skills"]["demo"]["synced_to"], ["codex", "qoder"])
        original = Path.symlink_to
        def fail_qoder(path, *args, **kwargs):
            """只在 Qoder 创建链接的系统边界注入故障。

            参数：path 为目标，args/kwargs 为原调用参数。返回：真实方法结果，指定端点抛 OSError。
            """
            if path.parent == self.parent:
                raise OSError("fixture: link unavailable")
            return original(path, *args, **kwargs)
        with patch.object(Path, "symlink_to", fail_qoder):
            report = operate("other", "codex,qoder", "sync", True)
        self.assertTrue(report["failed"])
        self.assertEqual([r["status"] for r in report["sync_results"]], ["linked", "error"])
        self.assertEqual(ledger.load_manifest()["skills"]["other"]["synced_to"], ["codex"])

    def test_failed_link_creation_removes_observed_stale_record(self):
        """旧账曾正确，但实际链接已缺失且重新创建失败时，不应继续声称已同步。

        返回：无；只在建链系统调用注入故障，并检查真实回滚后的磁盘及账本。
        """
        self.make_skill(self.parent / "existing")
        self.install("qoder")
        link = self.parent / "demo"
        self.assertEqual(ledger.load_manifest()["skills"]["demo"]["synced_to"], ["qoder"])
        link.unlink()
        with patch.object(Path, "symlink_to", side_effect=OSError("fixture: cannot create link")):
            report = operate("demo", "qoder", "sync", True)
        self.assertTrue(report["failed"])
        self.assertEqual((report["sync_results"][0]["status"], report["sync_results"][0]["state"]), ("error", "missing"))
        self.assertFalse(os.path.lexists(link))
        self.assertEqual(ledger.load_manifest()["skills"]["demo"]["synced_to"], [])

    def test_interruption_report_and_next_writer_fails_closed(self):
        """在发布后、记账前退出真实进程；保留现场并拒绝下一次盲写。

        返回：无。
        """
        self.install()
        before = self.manifest.read_bytes()
        (self.src / "changed").touch()
        code = ("import os,sys;sys.path.insert(0,sys.argv[1]);import install_skill,registry_manifest;"
                "registry_manifest.save_manifest=lambda data:os._exit(73);"
                "install_skill.install(sys.argv[2],'local',None,'',None,True)")
        process = subprocess.run([sys.executable, "-B", "-c", code, str(SCRIPTS), str(self.src)], timeout=30)
        self.assertEqual(process.returncode, 73)
        journal = self.manifest.parent / "pending-transaction.json"
        raw = journal.read_bytes()
        self.assertTrue(any(step[0] == "exchange" for step in json.loads(raw)["steps"]))
        self.assertIn("interrupted_transaction", [r["code"] for r in self.command("manage_registry", "doctor", code=1)["findings"]])
        self.command("install_skill", self.src, "--apply", code=1)
        self.assertEqual(journal.read_bytes(), raw)
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_backup_identity_drift_corruption_and_link_text(self):
        """两端实体同秒接管各自恢复；身份不符、损坏和漂移均保留现场。

        返回：无。
        """
        q = self.make_skill(self.parent / "demo")
        c = self.make_skill(self.home / ".codex/skills/demo")
        self.cli("qoder")
        self.cli("codex")
        for p, text in ((q, "q"), (c, "c")):
            (p / "marker").write_text(text)
        fixed = 1796688000000000000
        with patch("package_store.time.time_ns", return_value=fixed):
            q_report = install_skill.install(str(self.src), "local", None, "", "qoder", True)
            c_report = sync_to_agents.sync(self.pkg, "codex", True, False, self.backups)
        q_archive = Path(q_report["sync_results"][0]["backup"])
        c_archive = Path(c_report["synced"][0]["backup"])
        for archive in (q_archive, c_archive):
            self.assertTrue(archive.name.endswith(f"-{fixed:020d}.tar.gz"))
        self.assertNotEqual(q_archive.name, c_archive.name)
        original = q_archive.read_bytes()
        before = self.manifest.read_bytes()
        for bad in (b"corrupt", c_archive.read_bytes()):
            q_archive.write_bytes(bad)
            self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply", code=1)
            self.assertEqual(q.readlink(), self.pkg)
            self.assertEqual(self.manifest.read_bytes(), before)
        q_archive.write_bytes(original)
        q.unlink()
        q.symlink_to("another")
        self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply", code=1)
        self.assertEqual(os.readlink(q), "another")
        self.assertEqual(self.manifest.read_bytes(), before)
        q.unlink()
        q.symlink_to(self.pkg)
        self.command("sync_to_agents", self.pkg, "--agents", "all", "--restore", "--apply")
        self.assertEqual(((q / "marker").read_text(), (c / "marker").read_text()), ("q", "c"))
        self.assertEqual(ledger.load_manifest()["skills"]["demo"]["synced_to"], [])
        q.rename(self.root / "saved-q")
        q.symlink_to("../external-target")
        self.command("manage_registry", "sync", "demo", "--agents", "qoder", "--apply")
        self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply")
        self.assertEqual(os.readlink(q), "../external-target")

    def test_restore_entity_with_internal_link_via_directory_alias(self):
        """经逻辑别名接管并从同物理端点恢复，包内相对链接仍指向原实体内容。

        返回：无；核对链接文本、目标文件、备份身份与出账结果。
        """
        physical = self.root / "physical-skills"
        entity = self.make_skill(physical / "demo")
        (entity / "data").mkdir()
        (entity / "data/original").write_text("local data")
        (entity / "local-link").symlink_to("data/original")
        self.config.mkdir()
        self.parent.symlink_to(physical)
        report = self.install("qoder")
        self.assertTrue(Path(report["sync_results"][0]["backup"]).is_file())
        self.assertEqual(entity.readlink(), self.pkg)
        self.assertEqual(self.command("manage_registry", "list")["demo"]["synced_to"], ["qoder"])
        result = self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply")
        self.assertEqual(len(result["restored"]), 1)
        self.assertFalse(entity.is_symlink())
        self.assertEqual((entity / "local-link").readlink(), Path("data/original"))
        self.assertEqual((self.parent / "demo/local-link").read_text(), "local data")
        self.assertEqual(self.command("manage_registry", "list")["demo"]["synced_to"], [])

    def test_case_variant_backup_paths_new_and_legacy_identity(self):
        """同一个端点从三种大小写拼写访问时，规范归档与旧拼写散列归档均能无歧义恢复。

        返回：无；真实接管并校验两种格式恢复的原始内容。
        """
        base = self.home / "AgentConfig"
        target = self.make_skill(base / "skills/demo")
        (target / "local").write_text("original")
        upper = self.home / "AGENTCONFIG"
        lower = self.home / "agentconfig"
        self.assertTrue(base.samefile(upper) and base.samefile(lower))
        os.environ["QODER_CONFIG_DIR"] = str(upper)
        first = Path(self.install("qoder")["sync_results"][0]["backup"])
        self.assertEqual(package_store.backup_prefix("agent", target), package_store.backup_prefix("agent", upper / "SKILLS/DEMO"))
        os.environ["QODER_CONFIG_DIR"] = str(lower)
        result = self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply")
        self.assertEqual(result["restored"][0]["backup"], str(first))
        self.assertEqual((target / "local").read_text(), "original")

        old_text = str(upper / "skills/demo")
        old_digest = hashlib.sha256(os.fsencode(old_text)).hexdigest()
        archive = self.backups / f"agent-demo-{old_digest}-09999999999999999999.tar.gz"
        with tarfile.open(archive, "w:gz", pax_headers={"easy.kind": "agent", "easy.target": old_text}) as old:
            old.add(target, arcname="demo")
        self.command("manage_registry", "sync", "demo", "--agents", "qoder", "--apply")
        result = self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply")
        self.assertEqual(result["restored"][0]["backup"], str(archive))
        self.assertEqual((target / "local").read_text(), "original")
        self.assertFalse(target.is_symlink())

    def test_case_variant_backup_root_and_missing_tail_are_readonly(self):
        """不同拼写的迁移目录及其尚不存在的子树都必须在建锁或分配归档前拒绝。

        返回：无；对比每次预览和正式命令前后的目录快照。
        """
        plugin = self.home / ".gemini/config/plugins/migrated-settings/skills"
        plugin.mkdir(parents=True)
        variant = self.home / ".GEMINI/CONFIG/PLUGINS/MIGRATED-SETTINGS/SKILLS"
        self.assertTrue(variant.samefile(plugin))
        self.make_skill(self.parent / "demo")
        before = set(self.root.rglob("*"))
        for root in (variant, variant / "Future/archives"):
            for flags in ([], ["--apply"]):
                result = self.command("sync_to_agents", self.src, "--agents", "qoder", "--backup-dir", root, *flags, code=1)
                self.assertIn("只读迁移插件", result["error"])
                self.assertEqual(set(self.root.rglob("*")), before)

    def test_readonly_backup_root_rejected_before_any_write(self):
        """备份环境变量和 CLI 覆盖均不能经别名将归档或暂存写入已知迁移插件根。

        返回：无；核对目录树、实体内容、账本与只读现场。
        """
        entity = self.make_skill(self.parent / "demo")
        plugin = self.home / ".gemini/config/plugins/migrated-settings/skills"
        profile = self.home / ".t3/userdata/providers/antigravity/profile/config/plugins/migrated-settings/skills"
        plugin.mkdir(parents=True)
        profile.mkdir(parents=True)
        alias = self.root / "backup-alias"
        alias.symlink_to(profile)
        before = set(self.root.rglob("*"))
        for flags in ([], ["--apply"]):
            with patch.dict(os.environ, {"EASY_SKILLS_MANAGER_BACKUP_DIR": str(plugin)}):
                error = self.command("install_skill", self.src, "--agents", "qoder", *flags, code=1)["error"]
                self.assertIn("只读迁移插件", error)
            self.command("sync_to_agents", self.src, "--agents", "qoder", "--backup-dir", alias / "not-created", *flags, code=1)
        with patch.dict(os.environ, {"EASY_SKILLS_MANAGER_BACKUP_DIR": str(plugin)}), patch("install_skill.tempfile.TemporaryDirectory", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "只读迁移插件"):
                install_skill.install("fixture/repo", "github", None, "", "qoder", True)
        self.assertEqual(set(self.root.rglob("*")), before)
        self.assertFalse(entity.is_symlink())
        self.install()
        data = self.manifest.read_bytes()
        (self.src / "changed").touch()
        with patch.dict(os.environ, {"EASY_SKILLS_MANAGER_BACKUP_DIR": str(alias / "new")}):
            self.command("manage_registry", "update", "demo", "--apply", code=1)
        self.assertFalse((self.pkg / "changed").exists())
        self.assertEqual(self.manifest.read_bytes(), data)
        self.assertEqual(list(profile.iterdir()), [])

    def test_registry_publish_refuses_readonly_tree_without_selectors(self):
        """没有同步端点也不能通过 registry 别名在主配置或 profile 的迁移插件下安装。

        返回：无；预览和 apply 都拒绝，既有包字节、插件目录和管理目录保持原样。
        """
        self.registry.parent.mkdir()
        for config in (self.home / ".gemini/config", self.home / ".t3/userdata/providers/antigravity/p/config"):
            plugin = config / "plugins/migrated-settings/skills"
            plugin.mkdir(parents=True)
            original = self.make_skill(plugin / "demo")
            marker = original / "original"
            marker.write_bytes(b"original package")
            for dest in (plugin, plugin / "Future/registry"):
                self.registry.symlink_to(dest)
                before = set(self.root.rglob("*"))
                for flags in ([], ["--apply"]):
                    row = self.command("install_skill", self.src, *flags, code=1)
                    self.assertIn("只读迁移插件", row["error"])
                    self.assertEqual(set(self.root.rglob("*")), before)
                    self.assertEqual(marker.read_bytes(), b"original package")
                self.registry.unlink()
        self.assertFalse(self.manifest.exists())
        self.assertFalse((self.registry.parent / "manager.lock").exists())

        self.registry.mkdir()
        plugin_alias = self.home / ".t3/userdata/providers/antigravity/target-only/config/plugins/migrated-settings/skills"
        plugin_alias.parent.mkdir(parents=True)
        plugin_alias.symlink_to(self.pkg)
        before = set(self.root.rglob("*"))
        for flags in ([], ["--apply"]):
            row = self.command("install_skill", self.src, *flags, code=1)
            self.assertIn("registry 发布目标", row["error"])
            self.assertEqual(set(self.root.rglob("*")), before)
        self.assertFalse(plugin_alias.exists())

    def test_registry_stage_checks_chosen_directory_before_creation(self):
        """只读根别名若落在本次选中的暂存位置，持锁发布也不能创建该目录。

        返回：无；固定目录名仅供定位，物理边界检查、建锁和事务撤销都使用真实实现。
        """
        import uuid
        nonce = uuid.UUID("a903721d-5e7e-4e45-9fe5-9acc9d23f7f1")
        self.registry.mkdir(parents=True)
        stage = self.registry / (".easy-stage-" + nonce.hex)
        plugin = self.home / ".gemini/config/plugins/migrated-settings/skills"
        plugin.parent.mkdir(parents=True)
        plugin.symlink_to(stage)
        with patch.object(ledger.uuid, "uuid4", return_value=nonce), self.assertRaisesRegex(ValueError, "registry 暂存位置"):
            with ledger.transaction("发布 demo") as tx:
                package_store.publish(tx, self.src, self.pkg, self.backups)
        self.assertFalse(os.path.lexists(stage))
        self.assertFalse(os.path.lexists(self.pkg))
        self.assertTrue(plugin.is_symlink())
        self.assertFalse(plugin.exists())
        self.assertFalse(self.manifest.exists())

    def test_incomplete_registry_index_blocks_remove_with_package_still_visible(self):
        """能读单包不等于能枚举整个仓库；不完整索引必须在任何解除或删包前拦截。

        返回：无；只在枚举边界注入错误，核对链接、包与账本原字节。
        """
        self.make_skill(self.parent / "existing")
        self.install("qoder")
        manifest = self.manifest.read_bytes()
        original = Path.iterdir

        def list_directory(path):
            """模拟仓库根不可枚举但仍能按已知名字访问。

            参数：path 为实际请求的目录。返回：目录迭代器；仅仓库根抛出 PermissionError。
            """
            if path == self.registry:
                raise PermissionError("registry enumeration unavailable")
            return original(path)

        with patch.object(Path, "iterdir", list_directory):
            report = doctor("demo")
            self.assertFalse(report["ok"])
            self.assertIn("registry_unobservable", [r["code"] for r in report["findings"]])
            with self.assertRaisesRegex(ValueError, "registry 索引不完整"):
                operate("demo", "all", "remove", True)
        self.assertEqual(self.manifest.read_bytes(), manifest)
        self.assertTrue((self.pkg / "SKILL.md").is_file())
        self.assertEqual((self.parent / "demo").readlink(), self.pkg)

    def test_registry_index_error_does_not_hide_ledger_and_endpoint_findings(self):
        """registry 为普通文件时，保留枚举错误、账本异常和其他可读端点的巡检结果。

        返回：无；具名及全局 doctor 均返回结构化结果，remove 拒绝且不改变现场。
        """
        self.make_skill(self.parent / "existing")
        self.install("qoder")
        data = ledger.load_manifest()
        data["skills"]["demo"]["synced_to"].append("unknown-endpoint")
        self.manifest.write_text(ledger.dump_yaml(data))
        before = self.manifest.read_bytes()
        self.registry.rename(self.root / "preserved-registry")
        self.registry.write_bytes(b"not a directory")
        link = self.parent / "demo"
        for selection in ([], ["demo"]):
            report = self.command("manage_registry", "doctor", *selection, code=1)
            self.assertFalse(report["ok"])
            errors = [row for row in report["findings"] if row["code"] == "registry_unobservable"]
            self.assertEqual(len(errors), 1)
            self.assertEqual((errors[0]["severity"], errors[0]["path"]), ("error", str(self.registry)))
            rest = {(r["code"], r["endpoint"]) for r in report["findings"] if r["skill"] == "demo"}
            self.assertIn(("broken_link", "qoder"), rest)
            self.assertIn(("manifest_only", None), rest)
            self.assertIn(("unknown_endpoint", "unknown-endpoint"), rest)
        self.command("manage_registry", "remove", "demo", "--apply", code=1)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(link.readlink(), self.pkg)
        self.assertEqual(self.registry.read_bytes(), b"not a directory")

    def test_doctor_reports_active_writer_without_diagnosing_transient_disk(self):
        """另一个进程持真实写锁且已发布未记账时只提示进行中，不报告磁盘漂移。

        返回：无；正常提交后同一 doctor 返回健康，日志被清理。
        """
        self.command("manage_registry", "doctor")
        self.assertFalse(self.manifest.parent.exists())
        with ledger.transaction("安装 demo") as tx:
            package_store.publish(tx, self.src, self.pkg, self.backups)
            journal = self.manifest.parent / "pending-transaction.json"
            original = journal.read_bytes()
            result = self.command("manage_registry", "doctor", "demo")
            self.assertTrue(result["ok"])
            self.assertEqual([(r["code"], r["level"]) for r in result["findings"]], [("transaction_in_progress", "info")])
            self.assertEqual(journal.read_bytes(), original)
            tx.data["skills"]["demo"] = {"source_type": "local", "source": str(self.src), "synced_to": []}
        self.assertFalse(journal.exists())
        self.assertEqual(self.command("manage_registry", "doctor", "demo")["findings"], [])

    def test_documented_cli_invocations_do_not_cache_bytecode(self):
        """在没有缓存的可写 manager 副本中，按文档原样调用所有只读命令。

        返回：无；禁用测试环境中的隐式 -B 替代，并比较每个命令前后的完整目录快照。
        """
        manager = self.root / "checkout/easy-skills-manager"
        shutil.copytree(SCRIPTS.parent, manager, ignore=shutil.ignore_patterns(".git", ".easy-coding", ".antigravitycli", "__pycache__", "*.pyc"))
        self.assertTrue(os.access(manager / "scripts", os.W_OK))
        env = os.environ.copy()
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        before = set(self.root.rglob("*"))
        commands = (("detect_agents.py", "--markdown"), ("manage_registry.py", "list", "--json"),
                    ("manage_registry.py", "doctor"), ("install_skill.py", str(self.src), "--agents", "all"),
                    ("sync_to_agents.py", str(self.src)), ("validate_skill_package.py", ".", "--json"),
                    ("repair_skill_package.py", str(self.src)))
        for script, *args in commands:
            with self.subTest(script=script, args=args):
                run = subprocess.run(["python3", "scripts/" + script, *args], cwd=manager, env=env, text=True, capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
                self.assertEqual(set(self.root.rglob("*")), before)

    def test_legacy_archive_and_invalid_member(self):
        """无身份旧归档报人工归属；按逻辑 hash 的旧归档只允许安全成员。

        返回：无。
        """
        self.make_skill(self.parent / "existing")
        self.install("qoder")
        link = self.parent / "demo"
        self.backups.mkdir()
        (self.backups / "pre-install-demo-20200101.tar.gz").touch()
        report = self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply", code=1)
        self.assertIn("人工归属", report["errors"][0]["reason"])
        digest = hashlib.sha256(str(link).encode()).hexdigest()[:12]
        old = self.backups / f"pre-symlink-demo-{digest}.tar.gz"
        with tarfile.open(old, "w:gz") as archive:
            archive.add(self.src, arcname="unexpected-root")
        self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply", code=1)
        self.assertEqual(link.readlink(), self.pkg)
        with tarfile.open(old, "w:gz") as archive:
            archive.add(self.src, arcname="demo")
        self.command("sync_to_agents", self.pkg, "--agents", "qoder", "--restore", "--apply")
        self.assertFalse(link.is_symlink())
        self.assertTrue((link / "SKILL.md").is_file())

    def test_doctor_union_content_digest_and_no_remote_fetch(self):
        """巡检区分确定异常和提示；摘要忽略缓存及 mtime，远程来源不执行。

        返回：无。
        """
        self.install()
        os.utime(self.src / "SKILL.md", (10, 10))
        (self.src / ".antigravitycli").mkdir()
        (self.src / ".antigravitycli/cache").touch()
        self.assertTrue(self.command("manage_registry", "doctor", "demo")["ok"])
        (self.src / "changed").touch()
        self.make_skill(self.registry / "disk-only")
        self.make_skill(self.parent / "existing")
        (self.parent / "demo").symlink_to(self.pkg)
        self.make_skill(self.home / ".codex/skills/demo")
        wrong = self.home / ".gemini/skills/demo"
        wrong.parent.mkdir(parents=True)
        wrong.symlink_to(self.src)
        missing = self.parent / "manifest-only"
        missing.symlink_to(self.registry / "manifest-only")
        data = ledger.load_manifest()
        data["skills"]["manifest-only"] = {"source_type": "github", "source": "owner/repo", "synced_to": ["qoder"]}
        self.manifest.write_text(ledger.dump_yaml(data))
        with patch("install_skill.fetch_from_github", side_effect=AssertionError), patch("install_skill.fetch_from_script", side_effect=AssertionError):
            rows = doctor()["findings"]
        self.assertTrue({"source_differs", "disk_only", "manifest_only", "unrecorded_link", "entity_drift", "wrong_link", "broken_link", "not_comparable"}.issubset({r["code"] for r in rows}))
        self.assertEqual(rows, self.command("manage_registry", "doctor", code=1)["findings"])
        for row in rows:
            self.assertTrue({"code", "skill", "path", "endpoint", "expected", "actual", "level"} <= row.keys())
