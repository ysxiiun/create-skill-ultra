#!/usr/bin/env python3
"""解析 Qoder IDE / CLI 共用的配置位置。

覆盖项按调用时的环境读取，不缓存用户路径。
"""

from __future__ import annotations

import os
from pathlib import Path

QODER_CLI_NAMES = ("qoder", "qodercli")


def qoder_config_dir() -> Path:
    """读取当前配置覆盖，空值回退到用户默认目录。

    返回：展开波浪号后的配置根。
    """
    return Path(os.environ.get("QODER_CONFIG_DIR") or "~/.qoder").expanduser()
