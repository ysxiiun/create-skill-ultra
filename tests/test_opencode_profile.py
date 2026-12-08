"""在临时 shell 环境验证 OpenCode 的原生端点和兼容设置。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from isolated import IsolatedCase, SCRIPTS
from opencode_profile import inspect_opencode_compat

BLOCK = ("# >>> easy-skills-manager: OpenCode Claude skill compatibility >>>\n"
         "export OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1\n"
         "# <<< easy-skills-manager: OpenCode Claude skill compatibility <<<\n")
START, COMMAND, END = BLOCK.splitlines()
KEYS = ("OPENCODE_DISABLE_CLAUDE_CODE_SKILLS", "OPENCODE_DISABLE_CLAUDE_CODE")
RESTART = "请新开终端，并从新环境重启 OpenCode 应用后生效"


class OpenCodeTests(IsolatedCase):

    """覆盖目录准入、只读提示、原子追加、幂等与非致命降级。

    @since 2026-12-08
    @author Easy Coding With Qoder
    """

    def setUp(self):
        """为每个用例独立准备原生配置路径与示例包。

        返回：无。
        """
        super().setUp()
        self.base = self.home / ".config/opencode"
        self.native = self.base / "skills"
        self.src = self.make_skill(self.root / "demo")
        self.rc = self.home / ".zshrc"

    def ready(self):
        """只提供安装证据，不预建 skills。

        返回：无。
        """
        self.cli("opencode")
        self.base.mkdir(parents=True)

    def test_all_and_explicit_initialize_only_native_directory(self):
        """两种选择器均计划 mkdir，实际写时仅初始化原生目录。

        返回：无。
        """
        self.ready()
        for selector in ("all", "opencode"):
            plan = self.command("sync_to_agents", self.src, "--agents", selector)
            self.assertEqual(plan["planned"][0]["mkdir"], str(self.native))
            self.assertEqual(plan["profile"]["block"], BLOCK)
            self.assertEqual(plan["profile"]["path"], str(self.rc))
            self.assertFalse(self.native.exists())
            self.assertFalse(self.rc.exists())
            self.assertFalse(self.registry.parent.exists())
        self.command("install_skill", self.src, "--agents", "all", "--apply")
        self.assertEqual((self.native / "demo").readlink(), self.registry / "demo")
        self.command("manage_registry", "unsync", "demo", "--agents", "opencode", "--apply")
        self.native.rmdir()
        self.command("manage_registry", "sync", "demo", "--agents", "opencode", "--apply")
        self.assertEqual((self.native / "demo").readlink(), self.registry / "demo")
        self.assertFalse((self.home / ".claude").exists())
        self.assertFalse((self.home / ".agents").exists())

    def test_requires_both_cli_and_config_and_refuses_compat_alias(self):
        """任一前置缺席都不建父目录或 profile，物理别名不能绕过兼容目录边界。

        返回：无。
        """
        cli = self.cli("opencode")
        self.command("install_skill", self.src, "--agents", "all", "--apply")
        self.assertFalse(self.base.exists())
        cli.unlink()
        self.base.mkdir(parents=True)
        for selector in ("all", "opencode"):
            self.command("manage_registry", "sync", "demo", "--agents", selector, "--apply")
            self.assertFalse(self.native.exists())
            self.assertFalse(self.rc.exists())
        self.cli("opencode")
        compat = self.home / ".claude/skills"
        compat.mkdir(parents=True)
        self.native.symlink_to(compat)
        self.command("manage_registry", "sync", "demo", "--agents", "opencode", "--apply")
        self.assertEqual(list(compat.iterdir()), [])
        self.assertFalse(self.rc.exists())

    def test_shells_preserve_bytes_permissions_and_repeat(self):
        """zsh/bash 都只追加一次，保留不可解码字节、原权限与用户行。

        返回：无。
        """
        self.ready()
        data = b"# user \xff\nlast-line"
        for shell, rc in (("zsh", self.rc), ("bash", self.home / ".bashrc")):
            os.environ["SHELL"] = "/bin/" + shell
            rc.write_bytes(data)
            rc.chmod(0o640)
            report = self.command("install_skill", self.src, "--agents", "opencode", "--apply")
            self.assertEqual(report["profile"]["path"], str(rc))
            self.assertIn(RESTART, report["profile"]["message"])
            expected = data + b"\n" + BLOCK.encode()
            self.assertEqual(rc.read_bytes(), expected)
            self.assertEqual(stat.S_IMODE(rc.stat().st_mode), 0o640)
            self.command("sync_to_agents", self.registry / "demo", "--agents", "opencode", "--apply")
            self.assertEqual(rc.read_bytes(), expected)
        self.command("manage_registry", "remove", "demo", "--apply")
        self.assertEqual((self.home / ".bashrc").read_bytes(), expected)

    def test_environment_and_exports_use_opencode_truth_table(self):
        """覆盖两个开关的真值、显式关闭、注释和用户已有导出。

        返回：无。
        """
        self.ready()
        for key in KEYS:
            for value, status in (("1", "enabled"), ("TrUe", "enabled"), ("0", "explicit_disabled"), ("false", "explicit_disabled"), ("yes", "explicit_disabled")):
                with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                    row = inspect_opencode_compat()
                    self.assertEqual((row["source"], row["status"]), ("environment", status))
                self.rc.write_text(f"# export {key}=1\nexport {key}='{value}' # user\n")
                before = self.rc.read_bytes()
                row = self.command("install_skill", self.src, "--agents", "opencode", "--apply")["profile"]
                self.assertEqual((row["source"], row["status"]), ("profile", status))
                self.assertEqual(before, self.rc.read_bytes())
        self.rc.write_text("# " + COMMAND + "\n")
        self.assertEqual(inspect_opencode_compat()["status"], "planned")
        with patch.dict(os.environ, {KEYS[0]: "false", KEYS[1]: "TRUE"}):
            self.assertEqual(inspect_opencode_compat()["status"], "enabled")

    def test_multivariable_exports_and_comment_boundaries(self):
        """多变量导出、字面井号和真实注释均按独立预期分类，不覆盖用户值。

        返回：无。
        """
        self.ready()
        key = "OPENCODE_DISABLE_CLAUDE_CODE_SKILLS"
        for text, status in ((f"export {key}=0 OTHER=x", "explicit_disabled"),
                             (f"export OTHER='a # b' {key}=TrUe # comment", "enabled"),
                             (f"export {key}=1#literal", "explicit_disabled"),
                             (f"export {key}='1#literal'", "explicit_disabled"),
                             (f"export {key}=1 # literal", "enabled"),
                             (f"export {key}=${{SWITCH:-1}}", "warning"),
                             (f"if test x; then export {key}=1; fi", "warning"),
                             (f"export {key}", "warning")):
            with self.subTest(text=text):
                data = (text + "\n").encode()
                self.rc.write_bytes(data)
                row = self.command("install_skill", self.src, "--agents", "opencode", "--apply")["profile"]
                self.assertEqual(row["status"], status)
                self.assertEqual(row["command"], COMMAND)
                self.assertEqual(self.rc.read_bytes(), data)
                self.assertTrue((self.native / "demo").is_symlink())
        self.rc.write_text(f"export OTHER=1 # {key}=0\n")
        self.assertEqual(inspect_opencode_compat()["status"], "planned")

    def test_conditional_and_compound_exports_are_not_effective(self):
        """条件、循环、函数及逻辑运算内的导出必须告警，不能据此推断环境或写入配置。

        返回：无；真实正向同步须保留每种 profile 的原始字节。
        """
        self.ready()
        key = "export OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1"
        for form in ("if false; then\n%s\nfi", "if true; then :; elif false; then\n%s\nfi",
                     "case x in\nx)\n%s\n;;\nesac", "for x in a; do\n%s\ndone", "if false; then\necho then fi\n%s\nfi",
                     "while false; do\n%s\ndone", "until true; do\n%s\ndone",
                     "{\n%s\n}", "f() {\n%s\n}", "function f {\n%s\n}", "(\n%s\n)",
                     "false && %s", "false || %s", "false &&\n%s", "cat <<'TEXT'\n%s\nTEXT"):
            with self.subTest(form=form):
                data = (form % key + "\n").encode()
                self.rc.write_bytes(data)
                row = self.command("install_skill", self.src, "--agents", "opencode", "--apply")["profile"]
                self.assertEqual((row["status"], row["command"]), ("warning", COMMAND))
                self.assertEqual(self.rc.read_bytes(), data)
        self.rc.write_text("if true; then printf '%s' 'if'; fi\nf() { :; }\n" + key + "\n")
        self.assertEqual(inspect_opencode_compat()["status"], "enabled")

    def test_repeat_select_and_do_blocks_never_enable_conditional_switch(self):
        """即使循环体看似无条件导出，零次 repeat、select 与独立 do 块也必须保留用户原文。

        返回：无；验证实际同步只告警，闭合循环之后的顶层开关则可以识别。
        """
        self.ready()
        for header in ("repeat 0 do", "repeat 0; do", "select choice in a b; do", "do"):
            with self.subTest(header=header):
                data = (header + "\n" + COMMAND + "\ndone\n").encode()
                self.rc.write_bytes(data)
                self.assertEqual(inspect_opencode_compat()["status"], "warning")
                report = self.command("install_skill", self.src, "--agents", "opencode", "--apply")
                self.assertEqual((report["profile"]["status"], report["profile"]["command"]), ("warning", COMMAND))
                self.assertEqual(self.rc.read_bytes(), data)
                self.rc.write_text(header + "\n:\ndone\n" + COMMAND + "\n")
                self.assertEqual(inspect_opencode_compat()["status"], "enabled")

    def test_arithmetic_shift_is_not_a_heredoc_and_profile_append_is_idempotent(self):
        """只在算术括号之外识别重定向，真实 here-document 及左右相邻的移位互不混淆。

        返回：无；验证预览、首次写入与再次同步的文件字节。
        """
        self.ready()
        data = b"n=$((1 << 2))\n(( n = (n << (1 + 1)) ))\nm=$((\n(n << 1) + 1\n)); cat <<'TEXT'\nnot a switch\nTEXT\n"
        self.rc.write_bytes(data)
        plan = self.command("install_skill", self.src, "--agents", "opencode")
        self.assertEqual(plan["profile"]["status"], "planned")
        self.assertEqual(self.rc.read_bytes(), data)
        self.assertEqual(self.command("install_skill", self.src, "--agents", "opencode", "--apply")["profile"]["status"], "written")
        self.assertEqual(self.command("manage_registry", "sync", "demo", "--agents", "opencode", "--apply")["profile"]["status"], "enabled")
        self.assertEqual(self.rc.read_bytes(), data + BLOCK.encode())

    def test_continued_export_preserves_explicit_zero(self):
        """LF/CRLF 的未转义行尾反斜杠连接变量名，不能覆盖用户的显式零值。

        返回：无；每种换行分别验证真实 CLI 的结果与原字节。
        """
        self.ready()
        for newline in (b"\n", b"\r\n"):
            data = b"export OPENCODE_DISABLE_CLAUDE_CODE_" + bytes([92]) + newline + b"SKILLS=0" + newline
            self.rc.write_bytes(data)
            row = self.command("install_skill", self.src, "--agents", "opencode", "--apply")["profile"]
            self.assertEqual((row["status"], row["source"]), ("explicit_disabled", "profile"))
            self.assertEqual(self.rc.read_bytes(), data)

    def test_unsafe_profiles_warn_without_blocking_links(self):
        """不跟随 profile 软链；拒写残缺标记、只读文件、未知 shell。

        返回：无。
        """
        self.ready()
        other = self.root / "other"
        other.write_text("keep")
        for case in ("symlink", "readonly", "start", "end", "changed", "unknown"):
            with self.subTest(case=case), patch.dict(os.environ):
                self.rc.unlink(missing_ok=True)
                if case == "symlink":
                    self.rc.symlink_to(other)
                elif case == "readonly":
                    self.rc.write_text("data")
                    self.rc.chmod(0o444)
                elif case == "unknown":
                    os.environ["SHELL"] = "/bin/fish"
                else:
                    self.rc.write_text({"start": START, "end": END, "changed": f"{START}\n# changed\n{END}"}[case])
                before = self.rc.read_bytes() if self.rc.exists() else None
                row = self.command("install_skill", self.src, "--agents", "opencode", "--apply")["profile"]
                self.assertEqual(row["status"], "warning")
                self.assertEqual(row["command"], COMMAND)
                self.assertTrue((self.native / "demo").is_symlink())
                self.assertEqual(self.rc.read_bytes() if self.rc.exists() else None, before)
        self.assertEqual(other.read_text(), "keep")

    def test_concurrent_positive_sync_appends_one_block(self):
        """两个真正独立的写进程在同一把 manager 锁下初始化一次。

        返回：无。
        """
        self.ready()
        args = [sys.executable, "-B", str(SCRIPTS / "install_skill.py"), str(self.src), "--agents", "opencode", "--apply", "--json"]
        processes = [subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        for process in processes:
            output = process.communicate(timeout=30)
            self.assertEqual(process.returncode, 0, output)
        self.assertEqual(self.rc.read_text(), BLOCK)
        self.assertEqual(self.command("manage_registry", "list")["demo"]["synced_to"], ["opencode"])

    def test_doctor_detect_and_failed_validation_do_not_write(self):
        """空库和只含兼容提示时健康，非法来源即使 apply 也不写配置。

        返回：无。
        """
        self.assertTrue(self.command("manage_registry", "doctor")["ok"])
        self.ready()
        self.assertEqual(self.command("manage_registry", "doctor")["findings"][0]["code"], "opencode_compat")
        probe = next(t for t in self.command("detect_agents") if t["id"] == "opencode")
        self.assertEqual(probe["profile"]["status"], "planned")
        self.make_skill(self.src, name="different")
        self.command("install_skill", self.src, "--agents", "opencode", "--apply", code=1)
        self.assertFalse(self.rc.exists())
        self.assertFalse(self.registry.parent.exists())
        self.assertFalse(self.native.exists())
