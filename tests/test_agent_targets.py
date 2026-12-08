"""隔离验证选择器、物理去重、只读引用及链接归属。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

from isolated import IsolatedCase
from agent_targets import discover_targets, select_targets


class AgentTargetsTests(IsolatedCase):

    """以真实目录和实际命令验证多端的准入口径。

    @since 2026-12-08
    @author Easy Coding With Qoder
    """

    def setUp(self):
        """准备两个完整 ID 及未安装的外部单包。

        返回：无。
        """
        super().setUp()
        self.src = self.make_skill(self.root / "demo")
        self.global_dir = self.home / ".gemini/config/skills"
        self.profiles = self.home / ".t3/userdata/providers/antigravity"
        self.ids = ["a" * 64, "b" * 64]

    def test_aggregate_fallback_and_exact_profile(self):
        """新旧全局与 T3 同时存在时只向指定集合铺设，缺失精确端点返回一。

        返回：无。
        """
        for name in ("antigravity", "antigravity-cli"):
            self.make_skill(self.home / ".gemini" / name / "skills/existing")
        self.global_dir.mkdir(parents=True)
        for key in self.ids:
            (self.profiles / key / "config/skills").mkdir(parents=True)
        def picked(raw):
            """取计划中实际准入的逻辑端点。

            参数：raw 为选择器。返回：端点 ID 集合。
            """
            return {t.agent for t in select_targets(raw, discover_targets())[0] if t.eligible}
        profiles = {"antigravity-t3@" + key for key in self.ids}
        self.assertEqual(picked("all"), {"antigravity-global"} | profiles)
        self.assertEqual(picked("antigravity-t3"), profiles)
        self.assertEqual(picked("antigravity-t3@" + self.ids[0]), {"antigravity-t3@" + self.ids[0]})
        for key in ("antigravity", "antigravity-cli", "antigravity-global"):
            self.assertEqual(picked(key), {key})
        self.command("install_skill", self.src, "--agents", "all", "--apply")
        self.assertFalse((self.home / ".gemini/antigravity/skills/demo").exists())
        (self.global_dir / "demo").unlink()
        self.global_dir.rmdir()
        self.assertEqual(picked("all"), {"antigravity", "antigravity-cli"} | profiles)
        self.command("manage_registry", "sync", "demo", "--agents", "antigravity-t3@a", code=1)
        self.profiles.rename(self.root / "detached")
        self.command("install_skill", self.src, "--agents", "antigravity-t3", code=1)
        self.assertEqual(picked("all"), {"antigravity", "antigravity-cli"})

    def test_dedup_and_selector_granularity(self):
        """集合即使只剩一个端点也不能接管，精确 ID 可接管并备份。

        返回：无。
        """
        cfg = self.profiles / self.ids[0] / "config"
        cfg.mkdir(parents=True)
        self.global_dir.mkdir(parents=True)
        (cfg / "skills").symlink_to(self.global_dir)
        self.make_skill(self.global_dir / "demo")
        for raw in ("all", "antigravity-t3", "antigravity-global,antigravity-t3@" + self.ids[0]):
            report = self.command("install_skill", self.src, "--agents", raw, "--apply")
            conflicts = [r for r in report["sync_results"] if r.get("warning")]
            self.assertEqual(len(conflicts), 1)
            self.assertFalse((self.global_dir / "demo").is_symlink())
        self.command("manage_registry", "sync", "demo", "--agents", "antigravity-t3@" + self.ids[0], "--apply")
        self.assertEqual((self.global_dir / "demo").readlink(), self.registry / "demo")
        self.assertEqual(self.command("manage_registry", "list")["demo"]["synced_to"], ["antigravity-t3@" + self.ids[0]])

    def test_readonly_reference_blocks_whole_removal(self):
        """主配置及 profile 内的直接、间接异名引用都整体拦截，不按账本猜路径。

        返回：无。
        """
        self.init_native_qoder()
        self.command("install_skill", self.src, "--agents", "qoder", "--apply")
        package = self.registry / "demo"
        link = self.parent / "demo"
        readonly = []
        for i, base in enumerate((self.home / ".gemini/config", self.profiles / self.ids[0] / "config")):
            p = base / "plugins/migrated-settings/skills/alias"
            p.parent.mkdir(parents=True)
            p.symlink_to(package if i == 0 else link)
            readonly.append(str(p))
        before = self.manifest.read_bytes()
        failure = self.command("manage_registry", "remove", "demo", "--apply", code=1)
        for p in readonly:
            self.assertIn(p, failure["error"])
        self.assertTrue(link.is_symlink())
        self.assertEqual(before, self.manifest.read_bytes())
        rows = self.command("manage_registry", "doctor", "demo")["findings"]
        self.assertEqual(sorted(r["path"] for r in rows if r["code"] == "readonly_reference"), sorted(readonly))
        self.assertEqual(len([t for t in self.command("detect_agents") if t["role"] == "read_only"]), 2)
        self.command("manage_registry", "sync", "demo", "--agents", "antigravity-global:migrated", "--apply", code=2)
        self.global_dir.symlink_to(Path(readonly[0]).parent)
        for op in ("sync", "unsync"):
            self.command("manage_registry", op, "demo", "--agents", "antigravity-global", "--apply")
        self.assertFalse((self.global_dir / "demo").is_symlink())
        self.assertTrue(Path(readonly[0]).is_symlink())

    def test_readonly_directory_aliases_follow_transitive_refs_and_bound_cycles(self):
        """目录别名中的传递引用整体阻断 remove，正常目录回环不无限递归。

        返回：无；核对实体、端点和账本原字节全部不变。
        """
        self.init_native_qoder()
        self.command("install_skill", self.src, "--agents", "qoder", "--apply")
        pkg, writable = self.registry / "demo", self.parent / "demo"
        original = (pkg / "SKILL.md").read_bytes()
        manifest = self.manifest.read_bytes()
        shared = self.root / "shared"
        shared.mkdir()
        (shared / "back").symlink_to(shared)
        (shared / "nested").mkdir()
        reference = shared / "nested/entry"
        reference.symlink_to(writable)
        aliases = []
        for config in (self.home / ".gemini/config", self.profiles / self.ids[0] / "config"):
            alias = config / "plugins/migrated-settings/skills/catalog"
            alias.parent.mkdir(parents=True)
            alias.symlink_to(shared)
            aliases.append(alias)
        for apply in ([], ["--apply"]):
            error = self.command("manage_registry", "remove", "demo", *apply, code=1)["error"]
            for alias in aliases:
                self.assertIn(str(alias / "nested/entry"), error)
        self.assertEqual((pkg / "SKILL.md").read_bytes(), original)
        self.assertEqual(writable.readlink(), pkg)
        self.assertEqual(self.manifest.read_bytes(), manifest)

        reference.unlink()
        self.assertTrue(self.command("manage_registry", "doctor", "demo")["ok"])
        unknown = aliases[0].parent / "unresolved"
        unknown.symlink_to("unresolved")
        error = self.command("manage_registry", "remove", "demo", "--apply", code=1)["error"]
        self.assertIn(str(unknown), error)
        self.assertEqual((pkg / "SKILL.md").read_bytes(), original)
        self.assertEqual(writable.readlink(), pkg)
        self.assertEqual(self.manifest.read_bytes(), manifest)

    def init_native_qoder(self):
        """让 Qoder 满足目录及安装证据两个条件。

        返回：无。
        """
        self.parent.mkdir(parents=True)
        (self.config / "settings.json").touch()

    def test_takeover_rejects_source_entity_and_ancestor_overlap(self):
        """本地源与待移动实体相同、互为祖先或被别名选中时，不生成自引用账本。

        返回：无；预览及执行均拒绝，原包、源和既有账本不变。
        """
        self.init_native_qoder()
        entity = self.make_skill(self.parent / "demo")
        alias = self.root / "logical-skills"
        alias.symlink_to(self.parent)
        for path in (entity, alias / "demo", self.make_skill(entity / "nested/demo")):
            for flags in ([], ["--apply"]):
                report = self.command("install_skill", path, "--agents", "qoder", *flags, code=1)
                self.assertIn("独立外部来源", report["error"])
                self.assertFalse(entity.is_symlink())
                self.assertTrue((path / "SKILL.md").is_file())
                self.assertFalse(self.registry.parent.exists())
        outer = self.make_skill(self.root / "outer/demo")
        other = self.make_skill(outer / "configuration/skills/demo")
        with patch.dict(os.environ, {"QODER_CONFIG_DIR": str(other.parent.parent)}):
            self.assertIn("独立外部来源", self.command("sync_to_agents", outer, "--agents", "qoder", "--apply", code=1)["error"])
        self.assertFalse(other.is_symlink())
        self.assertFalse(self.registry.parent.exists())

        (entity / "nested/demo/SKILL.md").unlink()
        self.command("install_skill", entity, "--apply")
        before = self.manifest.read_bytes()
        for flags in ([], ["--apply"]):
            report = self.command("manage_registry", "sync", "demo", "--agents", "qoder", *flags, code=1)
            self.assertIn("独立外部来源", report["error"])
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertFalse(entity.is_symlink())

    def test_codex_claude_qoder_and_all_cli_views(self):
        """自定义 Codex 根、Qoder 覆盖及缺席 Gemini 在四个入口中判断相同。

        返回：无。
        """
        codex = self.home / "custom-codex"
        self.make_skill(codex / "skills/existing")
        os.environ["CODEX_HOME"] = str(codex)
        self.make_skill(self.home / ".claude/skills/compat-only")
        self.init_native_qoder()
        probes = {r["id"]: r for r in self.command("detect_agents")}
        self.assertFalse(probes["claude"]["eligible"])
        self.assertEqual(probes["claude"]["cli_paths"], [])
        self.assertTrue(probes["gemini"]["reason"])
        self.assertEqual(probes["codex"]["parent"], str(codex / "skills"))
        def plan(rows):
            """只取能实际铺设的端点，不将未安装端算作可用。

            参数：rows 为逐端回执。返回：计划 ID 集合。
            """
            return {r["agent"] for r in rows["sync_results"] if r["status"] == "planned"}
        expected = {k for k, r in probes.items() if r["eligible"]}
        self.assertEqual(expected, {"codex", "qoder"})
        self.assertEqual(plan(self.command("install_skill", self.src, "--agents", "all")), expected)
        self.assertEqual(plan(self.command("sync_to_agents", self.src)), expected)
        self.command("install_skill", self.src, "--apply")
        self.assertEqual(plan(self.command("manage_registry", "sync", "demo")), expected)
        default = self.home / ".codex"
        default.symlink_to(codex)
        os.environ["CODEX_HOME"] = str(default)
        self.assertEqual(next(t.physical for t in discover_targets() if t.agent == "codex"), codex / "skills")

    def test_unobservable_endpoint_does_not_rollback_healthy_peer(self):
        """真实 CLI 在父路径为文件时逐端返回错误；未选中且不可观测的旧账保留。

        返回：无；同时检查可见成功、总退出码和最终账本。
        """
        self.init_native_qoder()
        self.command("install_skill", self.src, "--apply")
        invalid = self.home / ".codex/skills"
        invalid.parent.mkdir()
        invalid.write_text("not a directory")
        result = self.command("manage_registry", "sync", "demo", "--agents", "qoder,codex", "--apply", code=1)
        self.assertEqual([(r["agent"], r["status"], r["state"]) for r in result["sync_results"]],
                         [("qoder", "linked", "linked"), ("codex", "error", "unobservable")])
        self.assertEqual((self.parent / "demo").readlink(), self.registry / "demo")
        self.assertEqual(self.command("manage_registry", "list")["demo"]["synced_to"], ["qoder"])

        from registry_manifest import dump_yaml, load_manifest
        data = load_manifest()
        data["skills"]["demo"]["synced_to"] = ["codex", "gemini", "qoder"]
        self.manifest.write_text(dump_yaml(data))
        self.command("manage_registry", "sync", "demo", "--agents", "qoder", "--apply")
        self.assertEqual(self.command("manage_registry", "list")["demo"]["synced_to"], ["codex", "qoder"])
        self.assertEqual(invalid.read_text(), "not a directory")

    def test_case_variant_registry_and_all_logical_readonly_aliases(self):
        """同一只读根中的两个逻辑别名分别报告，包根及内部文件以卷与 inode 归属。

        返回：无；在真实大小写不敏感卷核对 doctor、remove 的路径及未变的现场。
        """
        self.init_native_qoder()
        self.command("install_skill", self.src, "--agents", "qoder", "--apply")
        package = self.registry / "demo"
        case_path = self.home / ".EASY-SKILLS/REGISTRY/DEMO"
        self.assertTrue(case_path.samefile(package))
        shared = self.root / "catalog"
        shared.mkdir()
        (shared / "pkg").symlink_to(case_path)
        (shared / "doc").symlink_to(case_path / "skill.MD")
        (shared / "loop").symlink_to(shared)
        plugin = self.home / ".gemini/config/plugins/migrated-settings/skills"
        plugin.mkdir(parents=True)
        for alias in ("first", "second"):
            (plugin / alias).symlink_to(shared)
        expected = {str(plugin / alias / ref) for alias in ("first", "second") for ref in ("pkg", "doc")}
        before, md = self.manifest.read_bytes(), (package / "SKILL.md").read_bytes()
        findings = self.command("manage_registry", "doctor", "demo")["findings"]
        self.assertEqual({r["path"] for r in findings if r["code"] == "readonly_reference"}, expected)
        for flags in ([], ["--apply"]):
            error = self.command("manage_registry", "remove", "demo", *flags, code=1)["error"]
            for path in expected:
                self.assertIn(path, error)
        self.assertEqual((self.parent / "demo").readlink(), package)
        self.assertEqual((package / "SKILL.md").read_bytes(), md)
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_case_variant_source_and_planned_targets_inside_source(self):
        """大小写变体实体不可接管，尚不存在的叶节点或 OpenCode 父目录也不能建在源内。

        返回：无；集合和精确选择器的预览与执行都应在写入前失败。
        """
        case_config = self.root / "Config"
        path = self.make_skill(case_config / "skills/demo")
        with patch.dict(os.environ, {"QODER_CONFIG_DIR": str(self.root / "CONFIG")}):
            self.assertTrue(path.samefile(self.root / "CONFIG/skills/demo"))
            for flags in ([], ["--apply"]):
                error = self.command("install_skill", path, "--agents", "qoder", *flags, code=1)["error"]
                self.assertIn("独立外部来源", error)
                self.assertFalse(path.is_symlink())
        (self.src / "config/skills").mkdir(parents=True)
        self.cli("qoder")
        os.environ["QODER_CONFIG_DIR"] = str(self.src.parent / "DEMO/CONFIG")
        self.cli("opencode")
        native = self.home / ".config/opencode"
        native.parent.mkdir()
        native.symlink_to(self.src)
        before = set(self.root.rglob("*"))
        for selector in ("all", "qoder", "opencode"):
            for flags in ([], ["--apply"]):
                report = self.command("sync_to_agents", self.src, "--agents", selector, *flags, code=1)
                self.assertIn("独立外部来源", report["error"])
                self.assertEqual(set(self.root.rglob("*")), before)
        self.assertFalse(os.path.lexists(self.src / "config/skills/demo"))
        self.assertFalse((native / "skills").exists())

    def test_case_variant_endpoint_dedup_and_opencode_protection(self):
        """已有端点用 inode，拟建端点用最近祖先身份；兼容目录不能通过不同拼写写入。

        返回：无；验证计划、实际链接、未创建的兼容目录与 shell profile。
        """
        from registry_paths import canonical_disk_path, existing_ancestor_identities, path_identity, physical_key
        base = self.home / "Profiles"
        base.mkdir()
        alias = self.home / "PROFILES"
        self.assertTrue(alias.samefile(base))
        self.assertEqual(canonical_disk_path(alias), base)
        self.assertEqual(path_identity(alias), (base.stat().st_dev, base.stat().st_ino))
        self.assertIsNone(path_identity(alias / "SKILLS"))
        ancestors, tail = existing_ancestor_identities(alias / "SKILLS")
        self.assertIn((base.stat().st_dev, base.stat().st_ino), ancestors)
        self.assertEqual(tail, ("SKILLS",))
        self.assertEqual(physical_key(alias / "SKILLS"), physical_key(base / "skills"))
        os.environ.update(QODER_CONFIG_DIR=str(alias), CODEX_HOME=str(base))
        targets = discover_targets()
        self.assertEqual(len(select_targets("qoder,codex", targets)[0]), 1)
        self.make_skill(base / "skills/existing")
        result = self.command("install_skill", self.src, "--agents", "qoder,codex", "--apply")
        self.assertEqual(len(result["sync_results"]), 1)
        self.assertEqual((base / "skills/demo").readlink(), self.registry / "demo")
        self.cli("opencode")
        native = self.home / ".config/opencode"
        native.parent.mkdir()
        for folder in (".claude", ".agents"):
            compat = self.home / folder
            compat.mkdir()
            native.symlink_to(self.home / folder.upper())
            for present in (False, True):
                if present:
                    (compat / "SKILLS").mkdir()
                row = self.command("manage_registry", "sync", "demo", "--agents", "opencode", "--apply")["sync_results"][0]
                self.assertEqual(row["status"], "skipped")
                self.assertFalse(os.path.lexists(compat / "skills/demo"))
                self.assertEqual((compat / "skills").exists(), present)
                self.assertFalse((self.home / ".zshrc").exists())
            native.unlink()

    def test_info_and_doctor_preserve_other_endpoints_on_observation_error(self):
        """Qoder 配置根是文件时只报告本端错误，其他可写端和只读引用仍可见。

        返回：无；验证具名与全局 doctor 的结构化异常及 info 的兼容状态。
        """
        codex = self.home / ".codex/skills"
        self.make_skill(codex / "existing")
        self.command("install_skill", self.src, "--agents", "codex", "--apply")
        self.config.write_text("not a directory")
        ref = self.home / ".gemini/config/plugins/migrated-settings/skills/ref"
        ref.parent.mkdir(parents=True)
        ref.symlink_to(self.registry / "demo")
        before = self.manifest.read_bytes()
        for names in ([], ["demo"]):
            report = self.command("manage_registry", "doctor", *names, code=1)
            self.assertFalse(report["ok"])
            row = next(r for r in report["findings"] if r["code"] == "endpoint_unobservable" and r["skill"] == "demo")
            self.assertEqual((row["severity"], row["endpoint"], row["path"]), ("error", "qoder", str(self.parent / "demo")))
            self.assertTrue(row["actual"] and row["expected"])
            self.assertIn(str(ref), [r["path"] for r in report["findings"] if r["code"] == "readonly_reference"])
        details = self.command("manage_registry", "info", "demo")
        self.assertEqual((details["links"]["qoder"], details["links"]["codex"]), ("unobservable", "ok"))
        self.assertTrue(details["link_errors"]["qoder"])
        self.assertEqual(details["readonly_references"], [str(ref)])
        self.assertEqual(details["readonly_uncertain"], [])
        unresolved = ref.parent / "unresolved"
        unresolved.symlink_to("unresolved")
        details = self.command("manage_registry", "info", "demo")
        self.assertEqual(details["readonly_references"], [str(ref)])
        self.assertEqual(details["readonly_uncertain"], [str(unresolved)])
        text = self.run_cli("manage_registry", "info", "demo")
        self.assertIn(str(ref), text)
        self.assertIn(str(unresolved), text)
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_direct_broken_indirect_and_unknown_paths(self):
        """仅直接受管链接允许解除，间接链接和账本中未知路径不授删权。

        返回：无。
        """
        self.init_native_qoder()
        self.command("install_skill", self.src, "--agents", "qoder", "--apply")
        pkg = self.registry / "demo"
        link = self.parent / "demo"
        link.unlink()
        indirect = self.root / "next"
        indirect.symlink_to(pkg)
        link.symlink_to(indirect)
        self.assertEqual(self.command("manage_registry", "info", "demo")["links"]["qoder"], "external")
        self.command("manage_registry", "unsync", "demo", "--agents", "qoder", "--apply")
        self.assertEqual(link.readlink(), indirect)
        from registry_manifest import dump_yaml, load_manifest
        unowned = self.root / "unowned-link"
        unowned.symlink_to(pkg)
        data = load_manifest()
        data["skills"]["demo"]["synced_to"].append(str(unowned))
        self.manifest.write_text(dump_yaml(data))
        self.command("manage_registry", "remove", "demo", "--apply")
        self.assertTrue(unowned.is_symlink())
        self.assertTrue(link.is_symlink())
        link.unlink()
        link.symlink_to(pkg)
        self.assertEqual(self.command("manage_registry", "doctor", "demo", code=1)["findings"][0]["code"], "broken_link")
        self.command("manage_registry", "unsync", "demo", "--agents", "qoder", "--apply")
        self.assertFalse(link.is_symlink())
