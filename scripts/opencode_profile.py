#!/usr/bin/env python3
"""静态检查 OpenCode 兼容开关；仅在正向同步提交之后追加用户 profile。

@since 2026-12-08
@author Easy Coding With Qoder
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from registry_manifest import atomic_write

KEYS = ("OPENCODE_DISABLE_CLAUDE_CODE_SKILLS", "OPENCODE_DISABLE_CLAUDE_CODE")
COMMAND = "export OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1"
START = "# >>> easy-skills-manager: OpenCode Claude skill compatibility >>>"
END = "# <<< easy-skills-manager: OpenCode Claude skill compatibility <<<"
BLOCK = f"{START}\n{COMMAND}\n{END}\n"
RESTART = "请新开终端，并从新环境重启 OpenCode 应用后生效"
KEY_NAME = re.compile(r"\bOPENCODE_DISABLE_CLAUDE_CODE(?:_SKILLS)?\b", re.ASCII)
ASSIGNMENT = re.compile(r'''[ \t]+([a-zA-Z_][a-zA-Z_0-9]*)=(?:'([^']*)'|"([^"$`\\!]*)"|([^\s'";$`\\|&()<>{}!*?~\[\]]*))(?=[ \t]|$)''')


SHELL_TOKENS = re.compile(r"&&|\|\||[;|&()]|[^\s;|&()]+")
COMPOUNDS = {"if": "fi", "case": "esac", "for": "loop_header", "while": "loop_header", "until": "loop_header", "select": "loop_header"}
HEREDOC = re.compile(r"(?<!<)<<(-?)(?!<)\s*(['\"]?)([\w.-]+)\2")


def shell_lines(text):
    """按 shell 引号与转义边界合并续行，去掉真正的注释，隔离 here-document 正文。

    参数：text 为 profile 文本。返回：逐个产出 (首行号, 逻辑语句, 隐去引号内容的结构文本)。
    """
    code, outline, documents = [], [], []
    quote, start, word_start, arithmetic = "", 1, True, 0
    for number, physical in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if documents:
            trim, delimiter = documents[0]
            if (physical.lstrip("\t") if trim else physical) == delimiter:
                documents.pop(0)
            elif KEY_NAME.search(physical):
                raise ValueError(f"第 {number} 行的开关位于 here-document，无法认定为有效导出")
            start = number + 1
            continue
        i, continued = 0, False
        while i < len(physical):
            char = physical[i]
            if char == "\\" and quote != "'":
                if i + 1 == len(physical):
                    continued = True
                    break
                code.append(physical[i:i + 2])
                outline.append("xx")
                i += 2
                word_start = False
                continue
            if not quote and not arithmetic:
                if char == "#" and word_start:
                    break
                if physical.startswith("((", i):
                    arithmetic = 2
                    code.append("((")
                    outline.append("xx")
                    word_start = False
                    i += 2
                    continue
            code.append(char)
            if quote:
                outline.append("x")
                if char == quote:
                    quote = ""
            elif char in ("'", '"', '`'):
                quote = char
                outline.append("x")
            elif arithmetic:
                if char == "(":
                    arithmetic += 1
                elif char == ")":
                    arithmetic -= 1
                # 保持结构文本与原文等长，但不把算术左移交给重定向识别。
                outline.append("x")
            else:
                outline.append(char)
            word_start = not quote and char in " \t"
            i += 1
        if continued:
            continue
        if quote or arithmetic:
            code.append("\n")
            outline.append("x")
            continue
        statement, structure = "".join(code), "".join(outline)
        yield start, statement, structure
        # 从去引号的结构确定重定向位置，再从原语句取真实界定符。
        for marker in re.finditer(r"(?<!<)<<(?!<)", structure):
            match = HEREDOC.match(statement, marker.start())
            if not match:
                raise ValueError(f"第 {start} 行含有无法静态识别的 here-document 界定符")
            documents.append((bool(match[1]), match[3]))
        code, outline, start, word_start = [], [], number + 1, True
    if quote or arithmetic or documents or code:
        raise ValueError("profile 末尾存在未结束的引号、算术表达式、续行或 here-document")


def profile_exports(text):
    """只认顶层无条件执行的字面 export；复杂或有条件的开关不会触发自动修改。

    参数：text 为 profile 全文。返回：最后一次有效导出的开关值；无法静态确定时抛出 ValueError。
    """
    values, stack = {}, []
    conditional = False
    for number, line, structure in shell_lines(text):
        tokens = SHELL_TOKENS.findall(structure)
        if not tokens:
            continue
        if KEY_NAME.search(line):
            code = line.strip().removesuffix(";").rstrip()
            position = len("export") if not stack and not conditional and code.startswith("export") else 0
            while position and position < len(code):
                match = ASSIGNMENT.match(code, position)
                if not match:
                    break
                if match[1] in KEYS:
                    values[match[1]] = next(v for v in match.groups()[1:] if v is not None)
                position = match.end()
            if position != len(code):
                raise ValueError(f"第 {number} 行的 OpenCode 开关不是可确定的顶层无条件导出；保留原配置")

        command, function, repeat_body = True, False, None
        for index, token in enumerate(tokens):
            if index == repeat_body:
                command, repeat_body = True, None
            if token in (";", "&&", "||", "|", "&"):
                command = True
            elif token == "(" or (token == "{" and (command or function)):
                stack.append(")" if token == "(" else "}")
                command, function = True, False
            elif token == ")":
                if stack and stack[-1] == ")":
                    stack.pop()
                command = True
            elif command and token == "repeat":
                # zsh 的次数后即可开始复合命令，不要求分号。
                repeat_body = index + 2
                command = False
            elif command and token == "do":
                if stack and stack[-1] == "loop_header":
                    stack[-1] = "done"
                else:
                    stack.append("done")
                command = True
            elif command and stack and token in ("fi", "esac", "done", "}") and (token == stack[-1] or (token == "done" and stack[-1] == "loop_header")):
                stack.pop()
                command = False
            elif command and token in COMPOUNDS:
                stack.append(COMPOUNDS[token])
                command = token in ("if", "while", "until")
            elif command and token == "function":
                command, function = False, True
            else:
                # then、fi 等作为普通命令的参数不改变控制栈。
                command = command and token in ("then", "else", "elif", "do", "!", "time")
        conditional = tokens[-1] in ("&&", "||", "|") or tokens[-2:] == ["(", ")"] or function or repeat_body is not None
    if stack or conditional:
        raise ValueError("profile 末尾存在未结束的控制流，不能安全追加顶层导出")
    return values


def inspect_opencode_compat():
    """静态读取环境和独立 export 行；不执行用户脚本、不创建锁。

    返回：含状态、来源、目标文件和手动命令的诊断信息。
    """
    shell = Path(os.environ.get("SHELL", "")).name
    filename = {"zsh": ".zshrc", "bash": ".bashrc"}.get(shell)
    path = Path.home() / filename if filename else None
    base = {"path": str(path) if path else None, "command": COMMAND}
    env = {k: os.environ[k] for k in KEYS if k in os.environ}
    if env:
        enabled = any(v.lower() in ("1", "true") for v in env.values())
        return {**base, "status": "enabled" if enabled else "explicit_disabled", "source": "environment",
                "message": "当前环境已关闭 Claude 技能兼容" if enabled else "保留显式未启用的环境开关"}
    if not path:
        return {**base, "status": "warning", "message": f"无法识别 shell：{shell}；请手动配置 {COMMAND}"}
    try:
        if path.is_symlink():
            raise ValueError("profile 是符号链接")
        if path.exists() and not path.is_file():
            raise ValueError("profile 不是普通文件")
        data = path.read_bytes() if path.exists() else b""
        text = data.decode("utf-8", errors="surrogateescape")
        lines = text.splitlines()
        markers = [line for line in lines if line.strip() in (START, END)]
        if markers and (markers != [START, END] or BLOCK.rstrip("\n") not in "\n".join(lines)):
            raise ValueError("残缺、重复或被修改的管理标记")
        values = profile_exports(text)
        if values:
            enabled = any(v.lower() in ("1", "true") for v in values.values())
            return {**base, "status": "enabled" if enabled else "explicit_disabled", "source": "profile",
                    "message": "profile 已配置；" + RESTART if enabled else "保留 profile 中显式未启用的值"}
        if not os.access(path.parent, os.W_OK | os.X_OK) or (path.exists() and not (path.stat().st_mode & 0o222 and os.access(path, os.W_OK))):
            raise ValueError("profile 不可写")
    except (OSError, ValueError) as exc:
        return {**base, "status": "warning", "message": f"{path}: {exc}；请手动配置 {COMMAND}"}
    return {**base, "status": "planned", "source": "unconfigured", "block": BLOCK,
            "message": f"将向 {path} 追加 {COMMAND}；{RESTART}"}


def ensure_opencode_compat():
    """调用方持 manager 锁时复查并一次原子追加；不让配置失败掩盖链接结果。

    返回：实际写入、跳过或非致命告警的报告。
    """
    report = inspect_opencode_compat()
    if report["status"] != "planned":
        return report
    path = Path(report["path"])
    try:
        mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
        data = path.read_bytes() if path.exists() else b""
        separator = b"\n" if data and not data.endswith(b"\n") else b""
        atomic_write(path, data + separator + BLOCK.encode(), mode)
    except OSError as exc:
        return {**report, "status": "warning", "message": f"{path}: {exc}；请手动配置 {COMMAND}"}
    return {**report, "status": "written", "source": "profile", "message": f"已写入 {path}；{RESTART}"}
