#!/usr/bin/env python3
"""环境体检（跨平台）：一条命令检查本仓库在这台电脑上是否配置正确。

用法：python scripts/doctor.py
检查项：Python 版本、git 与提交钩子、gitleaks、~/my-ai-agents 链接、workspace/agents.json / local.json、
        各智能体与自定义目录的技能链接（含断链、被占用、残留链接）。
输出：✓ 正常 · ! 警告 · ✗ 错误 · - 提示。有 ✗ 时退出码为 1。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    AGENTS_PATH, ConfigError, IS_WINDOWS, REPO_DIR, SKILLS_DIR, SYSTEM_AGENTS_PATH, agent_installed, expand_path,
    get_backups, git, home_link_path, is_link, link_status, list_skills, load_agents, load_local,
    points_into_any, python_cmd, same_path, setup_console, skill_agents, skill_roots, stale_links,
)


class Doctor:
    def __init__(self) -> None:
        self.errors = 0
        self.warnings = 0

    def ok(self, msg: str) -> None:
        print(f"  ✓ {msg}")

    def info(self, msg: str) -> None:
        print(f"  - {msg}")

    def warn(self, msg: str, fix: str = "") -> None:
        self.warnings += 1
        print(f"  ! {msg}" + (f"\n      修复：{fix}" if fix else ""))

    def err(self, msg: str, fix: str = "") -> None:
        self.errors += 1
        print(f"  ✗ {msg}" + (f"\n      修复：{fix}" if fix else ""))


def main() -> int:
    setup_console()
    d = Doctor()
    py = python_cmd()

    print("[运行环境]")
    v = sys.version_info
    if v >= (3, 8):
        d.ok(f"Python {v.major}.{v.minor}.{v.micro}（{sys.executable}）")
    else:
        d.err(f"Python {v.major}.{v.minor} 过低，需要 3.8+", "安装 Python 3.8 及以上版本")
    if shutil.which("git"):
        d.ok("git 可用")
        try:
            hooks = git("config", "--get", "core.hooksPath", check=False).stdout.strip()
        except OSError:
            hooks = ""
        hook_file = REPO_DIR / ".githooks" / "pre-commit"
        if hooks != ".githooks":
            d.err("提交钩子未启用，提交时不会自动扫描密钥", f"{py} scripts/bootstrap.py")
        elif not hook_file.is_file():
            d.err("提交钩子脚本 .githooks/pre-commit 不存在", "从仓库恢复 .githooks/pre-commit")
        elif not IS_WINDOWS and not os.access(str(hook_file), os.X_OK):
            d.err("提交钩子 .githooks/pre-commit 缺少可执行权限，Git 会跳过密钥扫描",
                  f"chmod +x .githooks/pre-commit（或运行 {py} scripts/bootstrap.py）")
        else:
            d.ok("提交钩子已启用（core.hooksPath=.githooks）")
    else:
        d.err("找不到 git 命令", "安装 Git 并加入 PATH")
    if shutil.which("gitleaks"):
        d.ok("gitleaks 已安装")
    else:
        d.warn("未安装 gitleaks，密钥扫描使用内置正则", "可选安装：https://github.com/gitleaks/gitleaks#installing")

    print("\n[仓库路径]")
    link = home_link_path()
    if same_path(link, REPO_DIR):
        d.ok(f"{link} 指向本仓库")
    elif os.path.lexists(str(link)):
        d.err(f"{link} 已存在但不是本仓库，SOUL.md 和技能中的 ~/my-ai-agents 路径会失效",
              "改名或删除该路径后重新运行 bootstrap.py，或设置 MY_AI_AGENTS_HOME")
    else:
        d.err(f"{link} 不存在，SOUL.md 和技能中的 ~/my-ai-agents 路径会失效", f"{py} scripts/bootstrap.py")

    print("\n[配置文件]")
    roots = skill_roots(SKILLS_DIR)
    try:
        skills = list_skills(SKILLS_DIR)
    except ConfigError as exc:
        d.err(str(exc))
        return 1
    registry: Dict[str, Dict[str, Any]] = {}
    linkable: Dict[str, Dict[str, Any]] = {}
    try:
        registry = load_agents()
        linkable = skill_agents(registry)
        reg_label = (f"{SYSTEM_AGENTS_PATH} + {AGENTS_PATH}"
                     if (REPO_DIR / SYSTEM_AGENTS_PATH).exists() and (REPO_DIR / AGENTS_PATH).exists()
                     else (SYSTEM_AGENTS_PATH if (REPO_DIR / SYSTEM_AGENTS_PATH).exists() else AGENTS_PATH))
        d.ok(f"{reg_label} 正常，共 {len(registry)} 个智能体（可链接技能：{', '.join(linkable) or '无'}）")
    except ConfigError as exc:
        d.err(str(exc), f"按 {SYSTEM_AGENTS_PATH} 顶部说明修正格式")
    saved: Dict = {}
    local: Dict = {}
    try:
        local = load_local()
        saved = local.get("link_skills") or {}
        if local:
            d.ok(f"local.json 正常；已保存的链接选择：智能体 {','.join(saved.get('agents', [])) or '（无）'}，"
                 f"自定义目录 {', '.join(saved.get('dirs', [])) or '无'}")
        else:
            d.info("没有 local.json（本机未保存链接选择）")
        for n in saved.get("agents", []):
            if registry and n not in registry:
                d.warn(f"local.json 中的智能体 {n} 不在 workspace/agents.json 里，会被忽略")
            elif registry and n not in linkable:
                d.warn(f"local.json 中的智能体 {n} 未配置 skills_dir，会被忽略")
    except ConfigError as exc:
        d.err(str(exc), "修正或删除 local.json 后重新运行 link_skills.py --save")

    print("\n[技能链接]")
    names = [s.name for s in skills]
    if not skills:
        d.info("system/skills/ 与 workspace/skills/ 下没有可链接的技能")
    saved_agents = set(saved.get("agents", []))
    targets: List = []
    for n, info in linkable.items():
        targets.append((info["label"], expand_path(info["skills_dir"]), n in saved_agents, agent_installed(info), f"--agents {n}"))
    for raw in saved.get("dirs", []):
        targets.append((f"自定义 {raw}", expand_path(raw), True, True, f'--dir "{raw}"'))

    for label, t, chosen, installed, fix_sel in targets:
        statuses = {s.name: link_status(s, t / s.name) for s in skills}
        linked = [k for k, v in statuses.items() if v == "linked"]
        broken = [k for k, v in statuses.items() if v == "broken"]
        occupied = [k for k, v in statuses.items() if v == "occupied"]
        missing = [k for k, v in statuses.items() if v == "missing"]
        stale = stale_links(t, names, roots)
        head = f"{label}（{t}）"
        if not installed and not chosen and not linked:
            d.info(f"{head}：未安装，跳过")
            continue
        repair = "--saved" if chosen else fix_sel
        if broken:
            d.err(f"{head}：断链 {', '.join(broken)}",
                  f"{py} scripts/link_skills.py {repair} --dry-run"
                  "（确认需要修复的链接后去掉 --dry-run）")
        if stale:
            d.err(f"{head}：残留断链 {', '.join(s.name for s in stale)}（对应技能已删除）",
                  f"{py} scripts/link_skills.py --prune {repair} --dry-run（确认补链和清理范围后去掉 --dry-run）")
        if occupied:
            d.warn(f"{head}：{', '.join(occupied)} 已被其他目录占用，未链接到本仓库", "确认后手动移走同名目录，再重新链接")
        if missing:
            if chosen:
                d.warn(f"{head}：已选择但未链接 {', '.join(missing)}", f"{py} scripts/link_skills.py --saved")
            elif linked:
                d.warn(f"{head}：部分技能未链接 {', '.join(missing)}", f"{py} scripts/link_skills.py {fix_sel}")
            else:
                d.info(f"{head}：已安装，未链接（如需：{py} scripts/link_skills.py {fix_sel}）")
        if skills and len(linked) == len(skills) and not stale:
            d.ok(f"{head}：已链接全部 {len(skills)} 个技能")

    backups = get_backups(local)
    if backups:
        print("\n[冲突备份]")
        for b in backups:
            original, backup = Path(b["original"]), Path(b["backup"])
            fix = f'{py} scripts/link_skills.py --unlink --dir "{original.parent}"'
            if not os.path.lexists(str(backup)):
                d.warn(f"备份已丢失：{backup}（原位置 {original}）", "确认无需还原后，从 local.json 的 link_backups 中删除这一条")
            elif is_link(original) and points_into_any(original, roots):
                d.ok(f"{original} 已链接到本仓库，原内容备份在 {backup}（撤销链接时自动还原）")
            elif not os.path.lexists(str(original)):
                d.warn(f"{original} 的链接已撤销，但备份还没还原：{backup}", fix)
            else:
                d.warn(f"{original} 已被其他内容占用，备份 {backup} 无法自动还原", "手动确认后处理")

    print()
    print(f"体检完成：{d.errors} 个错误，{d.warnings} 个警告")
    return 1 if d.errors else 0


if __name__ == "__main__":
    sys.exit(main())
