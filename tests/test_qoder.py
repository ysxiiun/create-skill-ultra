"""保留 Qoder 的配置覆盖、探测、同步、回退与公共仓库回归场景。

各用例通过共享隔离环境调用真实入口，不替换产品里的路径表。
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from isolated import IsolatedCase
import qoder_paths
import registry_manifest


class QoderTests(IsolatedCase):

    """验证 Qoder IDE 与两个 CLI 名称共用的用户级行为。

    所有包和环境标记仅存在于当前测试的临时 HOME。
    """

    def init_qoder(self):
        """使用一个有效的已有包作为初始化证据。

        返回：无。
        """
        self.make_skill(self.parent / "existing-skill")

    def probe(self):
        """通过只读探测命令查找 Qoder 结果。

        返回：Qoder 的证据和端点属性。
        """
        return next(item for item in self.command("detect_agents") if item["id"] == "qoder")

    def sync(self, path, *flags):
        """运行独立同步入口。

        参数：path 为包位置，flags 为可选开关。返回：同步报告。
        """
        return self.command("sync_to_agents", path, "--agents", "qoder", *flags)

    def test_default_and_custom_configuration_directory(self):
        """默认、显式和带波浪号的覆盖均在调用时解析。

        返回：无。
        """
        self.assertEqual(qoder_paths.qoder_config_dir(), self.config)
        del os.environ["QODER_CONFIG_DIR"]
        self.assertEqual(qoder_paths.qoder_config_dir(), self.home / ".qoder")
        os.environ["QODER_CONFIG_DIR"] = "~/qoder-profile"
        self.assertEqual(qoder_paths.qoder_config_dir(), self.home / "qoder-profile")

    def test_yaml_fallback_preserves_empty_sync_targets(self):
        """Ruby 写出的空映射与空列表保持各自类型。

        返回：无。
        """
        with patch.dict(sys.modules, {"yaml": None}):
            for value in ({"skills": {"sample-skill": {"synced_to": []}}}, {"skills": {}}):
                self.assertEqual(registry_manifest.load_yaml(registry_manifest.dump_yaml(value)), value)

    def test_detects_both_cli_names_and_each_install_marker(self):
        """分别验证两个可执行文件与两种安装标记。

        返回：无。
        """
        for name in ("qoder", "qodercli"):
            cli = self.cli(name)
            row = self.probe()
            self.assertEqual(row["cli_paths"], [str(cli)])
            self.assertEqual(row["status"], "installed-no-skills")
            cli.unlink()
        self.config.mkdir()
        for marker in ("settings.json", "installation_id"):
            path = self.config / marker
            path.touch()
            row = self.probe()
            self.assertEqual(row["install_markers"], [str(path)])
            self.assertEqual(row["status"], "installed-no-skills")
            path.unlink()

    def test_detects_skill_only_install_and_absent_install(self):
        """仅有有效包也应识别，无任何证据则跳过。

        返回：无。
        """
        self.assertEqual(self.probe()["status"], "skipped")
        self.init_qoder()
        self.assertEqual(self.probe()["skill_dirs"], {str(self.parent): 1})
        self.assertEqual(self.probe()["status"], "active")

    def test_install_dry_run_does_not_write_registry_or_links(self):
        """安装预览列出可用端，但不创建仓库等对象。

        返回：无。
        """
        self.init_qoder()
        src = self.make_skill(self.root / "sample-skill")
        report = self.command("install_skill", src, "--agents", "qoder")
        self.assertFalse(report["installed"])
        self.assertIn("qoder", [r["agent"] for r in report["available_agents"]])
        self.assertFalse(self.registry.parent.exists())
        self.assertFalse((self.parent / src.name).exists())

    def test_install_all_records_qoder_and_preserves_other_targets(self):
        """六个旧端点均有安装证据时一起同步并记账。

        返回：无。
        """
        parents = {"claude": self.home / ".claude/skills", "codex": self.home / ".codex/skills",
                   "gemini": self.home / ".gemini/skills", "antigravity": self.home / ".gemini/antigravity/skills",
                   "antigravity-cli": self.home / ".gemini/antigravity-cli/skills", "qoder": self.parent}
        self.cli("claude")
        for parent in parents.values():
            self.make_skill(parent / "existing")
        src = self.make_skill(self.root / "sample-skill")
        report = self.command("install_skill", src, "--agents", "all", "--apply")
        self.assertTrue(report["installed"])
        self.assertEqual({r["agent"] for r in report["sync_results"] if r["status"] == "linked"}, set(parents))
        self.assertEqual(set(self.command("manage_registry", "list")[src.name]["synced_to"]), set(parents))
        for parent in parents.values():
            self.assertEqual((parent / src.name).readlink(), self.registry / src.name)

    def test_sync_dry_run_apply_and_repeat(self):
        """预览、首次创建和重复同步返回各自的状态。

        返回：无。
        """
        self.init_qoder()
        src = self.make_skill(self.registry / "sample-skill")
        self.assertEqual(len(self.sync(src)["planned"]), 1)
        self.assertFalse((self.parent / src.name).exists())
        self.assertEqual(len(self.sync(src, "--apply")["synced"]), 1)
        self.assertEqual((self.parent / src.name).readlink(), src)
        self.assertEqual(self.sync(src, "--apply")["skipped"][0]["reason"], "symlink already correct")

    def test_external_source_dry_run_does_not_auto_install(self):
        """外部源只在正式同步时执行自动安装。

        返回：无。
        """
        self.init_qoder()
        src = self.make_skill(self.root / "sample-skill")
        self.assertEqual(len(self.sync(src)["planned"]), 1)
        self.assertFalse(self.registry.parent.exists())
        self.assertFalse((self.parent / src.name).exists())
        self.assertEqual(len(self.sync(src, "--apply")["synced"]), 1)
        self.assertEqual((self.parent / src.name).readlink(), self.registry / src.name)
        self.assertTrue((self.registry / src.name / "SKILL.md").is_file())

    def test_missing_skill_directory_is_skipped_without_creation(self):
        """缺少 Qoder 父目录时两个正向入口都不能建目录。

        返回：无。
        """
        src = self.make_skill(self.registry / "sample-skill")
        self.assertEqual(self.sync(src, "--apply")["skipped"][0]["reason"], "target skill parent does not exist")
        local = self.make_skill(self.root / src.name)
        report = self.command("install_skill", local, "--agents", "qoder", "--apply")
        self.assertEqual(report["sync_results"][0]["status"], "skipped")
        self.assertFalse(self.config.exists())

    def test_replaces_stale_link_and_backs_up_and_restores_real_directory(self):
        """单端接管断链和实体，预览不产生备份且恢复原始内容。

        返回：无。
        """
        self.init_qoder()
        src = self.make_skill(self.registry / "sample-skill")
        link = self.parent / src.name
        link.symlink_to(self.root / "missing-old-source")
        self.assertEqual(len(self.sync(src)["planned"]), 1)
        self.assertFalse(self.backups.exists())
        self.assertEqual(len(self.sync(src, "--apply")["synced"]), 1)
        self.assertEqual(link.readlink(), src)
        link.unlink()
        self.make_skill(link)
        (link / "local.txt").write_text("original Qoder content")
        self.assertEqual(len(self.sync(src)["planned"]), 1)
        backup = Path(self.sync(src, "--apply")["synced"][0]["backup"])
        self.assertTrue(backup.is_file())
        self.assertEqual(len(self.sync(src, "--restore")["planned"]), 1)
        self.assertTrue(link.is_symlink())
        self.assertEqual(len(self.sync(src, "--restore", "--apply")["restored"]), 1)
        self.assertFalse(link.is_symlink())
        self.assertEqual((link / "local.txt").read_text(), "original Qoder content")
        self.assertTrue(src.is_dir())

    def test_registry_sync_info_unsync_and_remove(self):
        """管理命令报告健康、只解除所属链接，并最终删除包与条目。

        返回：无。
        """
        self.init_qoder()
        src = self.make_skill(self.registry / "sample-skill")
        self.command("manage_registry", "sync", src.name, "--agents", "qoder", "--apply")
        self.assertIn("qoder: OK", self.run_cli("manage_registry", "info", src.name))
        self.command("manage_registry", "unsync", src.name, "--agents", "qoder", "--apply")
        self.assertFalse((self.parent / src.name).exists())
        self.assertTrue(src.is_dir())
        self.assertEqual(self.command("manage_registry", "list")[src.name]["synced_to"], [])
        self.command("manage_registry", "sync", src.name, "--agents", "qoder", "--apply")
        self.command("manage_registry", "remove", src.name, "--apply")
        self.assertFalse((self.parent / src.name).exists())
        self.assertFalse(src.exists())
        self.assertNotIn(src.name, self.command("manage_registry", "list"))


if __name__ == "__main__":
    unittest.main()
