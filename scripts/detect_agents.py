#!/usr/bin/env python3
"""只读列出用户级端点、安装证据及 OpenCode 兼容开关。

探测不会补建目录、追加 profile 或触发 Agent。
"""
from __future__ import annotations

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import json

from agent_targets import discover_targets
from opencode_profile import inspect_opencode_compat


def main():
    """按端点输出 JSON 或 Markdown；保留已有的表格与 JSON 列表入口。

    返回：成功为零。
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    rows = []
    for target in discover_targets():
        row = target.report()
        row["agent"] = target.label
        if target.agent == "opencode":
            row["profile"] = inspect_opencode_compat()
        rows.append(row)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print("| Agent | CLI / marker | Skill directory | Status | Role / reason |")
        print("| --- | --- | --- | --- | --- |")
        for row in rows:
            evidence = ", ".join(row["cli_paths"] + row["install_markers"]) or "not on PATH"
            directory = next(iter(row["skill_dirs"].items()))
            print(f"| {row['id']} | {evidence} | {directory[0]} ({directory[1]}) | {row['status']} | {row['role']} {row['reason']} |")
            if "profile" in row:
                print(f"| OpenCode profile | | {row['profile']['path']} | {row['profile']['status']} | {row['profile']['message']} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
