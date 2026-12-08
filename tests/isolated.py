"""创建独立用户环境；真实解释器、Ruby 与本地 Git 之外不继承宿主工具。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))


class IsolatedCase(unittest.TestCase):

    """隔离命令与进程内调用，测试结束时同时还原环境和临时目录缓存。

    @since 2026-12-08
    @author Easy Coding With Qoder
    """

    def setUp(self):
        """为当前用例生成全新的用户目录和受控 PATH。

        返回：无；所有资源由 unittest 清理。
        """
        temp = tempfile.TemporaryDirectory(prefix="easy-skills-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.tmp = self.root / "tmp"
        for directory in (self.home, self.bin, self.tmp):
            directory.mkdir()
        for name, executable in (("python3", sys.executable), ("ruby", shutil.which("ruby")), ("git", shutil.which("git"))):
            (self.bin / name).symlink_to(executable)
        self.config = self.home / "qoder-config"
        self.registry = self.home / ".easy-skills/registry"
        self.manifest = self.registry.parent / "manifest.yaml"
        self.backups = self.home / "backups"
        self.parent = self.config / "skills"
        env = {"HOME": str(self.home), "PATH": str(self.bin), "SHELL": "/bin/zsh",
               "CODEX_HOME": str(self.home / ".codex"), "QODER_CONFIG_DIR": str(self.config),
               "XDG_CONFIG_HOME": str(self.home / ".config"), "TMPDIR": str(self.tmp),
               "EASY_SKILLS_MANAGER_BACKUP_DIR": str(self.backups),
               "CREATE_SKILL_ULTRA_BACKUP_DIR": str(self.home / "legacy-backups"),
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0",
               "PYTHONDONTWRITEBYTECODE": "1", "LANG": "en_US.UTF-8"}
        for context in (patch.dict(os.environ, env, clear=True), patch.object(tempfile, "tempdir", str(self.tmp))):
            context.start()
            self.addCleanup(context.stop)

    def make_skill(self, path, name=None):
        """创建仅有入口文件的包，缺少可选伴随文件应只是警告。

        参数：path 为目标目录，name 为可选声明名。返回：包路径。
        """
        path.mkdir(parents=True, exist_ok=True)
        (path / "SKILL.md").write_text(f"---\nname: {name or path.name}\ndescription: Use when testing skill synchronization.\n---\n\n# Sample\n", encoding="utf-8")
        return path

    def cli(self, name):
        """创建只会成功退出的测试可执行文件。

        参数：name 为 CLI 名称。返回：假 CLI 的路径。
        """
        path = self.bin / name
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
        return path

    def run_cli(self, script, *args, code=0, python=None):
        """通过真实 CLI 边界执行命令并检查退出码。

        参数：script 为脚本名，args 为命令参数，code 为预期状态，python 可覆盖解释器。返回：完整 stdout。
        """
        result = subprocess.run([python or sys.executable, "-B", str(SCRIPTS / (script + ".py")), *map(str, args)],
                                cwd=self.home, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        return result.stdout

    def command(self, script, *args, code=0, python=None):
        """解析 CLI 的整个标准输出，不能夹杂日志。

        参数：script、args、code、python 同 run_cli。返回：解析后的单个 JSON 值。
        """
        return json.loads(self.run_cli(script, *args, "--json", code=code, python=python))

    def git_fixture(self, files):
        """通过本地对象流建立离线仓库，真实 clone 无需网络或用户 Git 配置。

        参数：files 为相对文件名到文本的映射。返回：通过环境映射到此仓库的 GitHub 简写。
        """
        repo = self.root / "bare.git"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(repo)], check=True, capture_output=True)
        stream = bytearray(b"commit refs/heads/main\ncommitter Fixture <fixture@localhost> 1 +0000\ndata 4\ntest\n")
        for name, text in files.items():
            data = text.encode()
            stream.extend(f"M 100644 inline {name}\ndata {len(data)}\n".encode() + data + b"\n")
        subprocess.run(["git", "-C", str(repo), "fast-import", "--quiet"], input=bytes(stream) + b"\ndone\n", check=True)
        os.environ.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"url.{repo.as_uri()}.insteadOf",
                          GIT_CONFIG_VALUE_0="https://github.com/fixture/repo")
        return "fixture/repo"
