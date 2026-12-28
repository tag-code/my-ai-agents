#!/usr/bin/env python3
"""新机器 / 新克隆后的一键初始化与本机卸载（跨平台）。

只改本仓库配置，以及创建 ~/my-ai-agents 链接；不会修改各智能体的配置文件。

用法：python scripts/bootstrap.py [--link-skills [链接参数...]]
      python scripts/bootstrap.py --uninstall [--dry-run]
  --link-skills   调用 scripts/link_skills.py 链接内置技能（use-bot / create-bot / update-bot / manage-agents），
                  后面的参数原样传给它，例如：
                    --link-skills                              交互选择（终端中）
                    --link-skills --agents claude,antigravity   只链接指定智能体
                    --link-skills --dir "~/.qoder/skills"       链接到自定义目录
                  详见 python scripts/link_skills.py -h
环境变量 MY_AI_AGENTS_HOME 可覆盖统一路径（默认 ~/my-ai-agents）。

Windows 说明：创建软链接需要“开发者模式”或管理员权限；失败时自动改用目录联接（Junction，
无需管理员）；仍失败则提示手动处理，不会复制文件。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Dict, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
from _common import (  # noqa: E402
    REPO_DIR, git, home_link_path, link_dir, report_link, same_path, setup_console,
)
import link_skills as link_skills_cli  # noqa: E402


# 安装前的钩子路径只从当前仓库的本地 Git 配置保存和恢复，绝不从同步文件读取。
INSTALL_KEY = "my-ai-agents.bootstrap"
HOOK_KEY = "core.hooksPath"
HOOK_PATH = ".githooks"


def local_config(name: str) -> Optional[str]:
    """区分本地未设置、空值和继承的全局配置。多值时避免覆盖用户设置。"""
    proc = git("config", "--local", "--no-includes", "--null", "--get-all", name, check=False)
    if proc.returncode == 1:
        return None
    proc.check_returncode()
    if proc.stdout.count("\0") != 1:
        raise _common.ConfigError(f"本仓库的 {name} 有多个值，请先核对。")
    return proc.stdout[:-1]


def read_install() -> Dict:
    if not same_path(Path(git("rev-parse", "--show-toplevel").stdout.rstrip("\n")), REPO_DIR):
        raise _common.ConfigError("当前档案库没有独立的 Git 仓库，拒绝修改上级仓库的配置。")
    raw = local_config(INSTALL_KEY)
    if raw is None:
        return {}
    try:
        state = json.loads(raw)
    except ValueError:
        state = None
    if (not isinstance(state, dict) or not isinstance(state.get("homes", []), list)
            or not all(isinstance(p, str) and "\0" not in p and Path(p).is_absolute()
                       for p in state.get("homes", []))
            or not isinstance(state.get("previous_hooks"), (str, type(None)))
            or "\0" in (state.get("previous_hooks") or "")):
        raise _common.ConfigError(f"本地安装记录 {INSTALL_KEY} 格式有误，请先核对。")
    return state


def save_install(state: Dict) -> None:
    git("config", "--local", INSTALL_KEY, json.dumps(state))


def setup_home_link(state: Dict) -> bool:
    link = home_link_path()
    if same_path(link, REPO_DIR) and not os.path.islink(str(link)) and link.exists():
        print(f"✓ 仓库本身就在 {link}")
        return True
    status = link_dir(REPO_DIR, link)
    if status == "exists-other":
        print(f"⚠ {link} 已存在且不是本仓库，未做修改（可设置 MY_AI_AGENTS_HOME 指定其他路径）")
        return True
    if status in ("symlink", "junction"):
        name = _common.path_key(link)
        homes = state.setdefault("homes", [])
        if name not in homes:
            homes.append(name)
            save_install(state)
    return report_link(status, REPO_DIR, link, "本仓库")


def setup_hooks(state: Dict) -> None:
    previous = local_config(HOOK_KEY)
    if previous != HOOK_PATH:
        state["previous_hooks"] = previous
        save_install(state)
        git("config", "--local", HOOK_KEY, HOOK_PATH)
    if not _common.IS_WINDOWS:
        targets = [REPO_DIR / ".githooks" / "pre-commit", *sorted((REPO_DIR / "scripts").glob("*.py"))]
        for f in targets:
            if f.exists():
                f.chmod(f.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print("✓ 已启用 .githooks（pre-commit 密钥扫描）")
    if not shutil.which("gitleaks"):
        print("  提示：未安装 gitleaks，将使用内置正则扫描（安装 gitleaks 可增强检测）")


def uninstall(state: Dict, *, dry_run: bool) -> int:
    """撤销本机安装，保留 Git 版本管理、远端和同步数据。"""
    current = local_config(HOOK_KEY)
    print("卸载预览（不做任何改动）" if dry_run else "卸载本机集成")
    if not link_skills_cli.uninstall_links(dry_run=dry_run):
        print("技能链接尚未清理完，保留仓库入口和 Git 配置，请核对后重试。")
        return 1

    for name in state.get("homes", []):
        link = Path(name)
        if _common.link_target(link) == _common.path_key(REPO_DIR):
            print(f"撤销仓库入口 {link}")
            if not dry_run:
                _common.remove_link(link)
        elif os.path.lexists(link):
            print(f"保留 {link}，该位置已变更。")

    if current == HOOK_PATH and "previous_hooks" in state:
        previous = state.get("previous_hooks")
        if previous is None:
            print(f"撤销本仓库的 {HOOK_KEY}={HOOK_PATH}，恢复 Git 默认或继承设置。")
            if not dry_run:
                git("config", "--local", "--unset", HOOK_KEY, r"^\.githooks$")
        else:
            print(f"恢复本仓库安装前的 {HOOK_KEY} 值。")
            if not dry_run:
                git("config", "--local", "--", HOOK_KEY, previous, r"^\.githooks$")
    elif "previous_hooks" in state:
        print(f"{HOOK_KEY} 已被改动，保留当前设置。")
    elif current == HOOK_PATH:
        print("未找到本工具设置钩子的记录，保留现有配置。")
    if not dry_run and state:
        git("config", "--local", "--unset", INSTALL_KEY)
    print("保留仓库文件、提交历史、分支和远端设置。")
    return 0


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser(description="my-ai-agents 初始化和本机卸载", allow_abbrev=False)
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--uninstall", action="store_true", help="撤销本机安装的技能链接、仓库入口和 Git 钩子设置")
    action.add_argument("--link-skills", action="store_true",
                        help="调用 link_skills.py 链接技能，传入指定的链接参数（见 link_skills.py -h）")
    ap.add_argument("-n", "--dry-run", action="store_true", help="只预览，不改动本机")
    args, rest = ap.parse_known_args()
    if rest and not args.link_skills:
        ap.error(f"无法识别的参数：{' '.join(rest)}（链接相关参数需要跟在 --link-skills 后面）")

    try:
        state = read_install()
        if args.uninstall:
            return uninstall(state, dry_run=args.dry_run)
        if args.dry_run:
            print(f"预览：检查仓库入口 {home_link_path()} 并启用本仓库的 {HOOK_KEY}={HOOK_PATH}。")
            return link_skills_cli.main([*rest, "--dry-run"]) if args.link_skills else 0
        setup_hooks(state)
        ok = setup_home_link(state)
    except subprocess.CalledProcessError as exc:
        print(f"✗ 读写本地 Git 配置失败：{exc.stderr or exc}", file=sys.stderr)
        return 1
    except (_common.ConfigError, OSError) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1
    code = 0
    if args.link_skills:
        print()
        code = link_skills_cli.main(rest)
    if code:
        return code
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
