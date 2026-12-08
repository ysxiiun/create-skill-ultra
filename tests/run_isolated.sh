#!/bin/sh
# 在干净 HOME 中执行原样验收命令，不加载用户 shell 启动文件。
#
# @since 2026-12-08
# @author Easy Coding With Qoder
set -eu
root=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/easy-skills-verify.XXXXXXXX")
trap '/bin/rm -rf -- "$root"' EXIT
/bin/mkdir -p "$root/home" "$root/tmp" "$root/bin"
/bin/ln -s "${EASY_TEST_PYTHON:-$(command -v python3)}" "$root/bin/python3"
/bin/ln -s "$(command -v ruby)" "$root/bin/ruby"
/bin/ln -s "$(command -v git)" "$root/bin/git"
/usr/bin/env -i HOME="$root/home" SHELL=/bin/zsh PATH="$root/bin" TMPDIR="$root/tmp" \
    CODEX_HOME="$root/home/.codex" QODER_CONFIG_DIR="$root/home/.qoder" XDG_CONFIG_HOME="$root/home/.config" \
    EASY_SKILLS_MANAGER_BACKUP_DIR="$root/backups" CREATE_SKILL_ULTRA_BACKUP_DIR="$root/legacy-backups" \
    PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 /bin/sh -c "$1"
