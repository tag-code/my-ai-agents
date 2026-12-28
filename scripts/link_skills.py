#!/usr/bin/env python3
"""把仓库中的技能链接到各 AI 智能体的技能目录（跨平台，由你决定链接到哪里）。

常用：
  python scripts/link_skills.py                                 交互选择（在终端中运行时）
  python scripts/link_skills.py --list                          查看各目录的链接状态
  python scripts/link_skills.py --agents claude,antigravity     只链接指定智能体
  python scripts/link_skills.py --agents-detected --exclude codex
  python scripts/link_skills.py --agents-all --dry-run
  python scripts/link_skills.py --dir "~/.qoder/skills, ~/.doubao/skills"
  python scripts/link_skills.py --agents claude --dir ~/.qoder/skills --save
  python scripts/link_skills.py --saved --prune                  按本机偏好补链并清理已删除技能的残留断链
  python scripts/link_skills.py --unlink --agents codex         撤销链接（只删指向本仓库的链接）
  python scripts/link_skills.py --adopt                         扫描本地新装的技能，交互勾选收编进仓库
  python scripts/link_skills.py --adopt my-skill --saved        按名称收编技能，并同步链接到本机常用智能体

智能体清单来自 workspace/agents.json，新增智能体时在其中加一项即可。
选择优先级：命令行参数 > --saved / 本机保存的选择（local.json）> 交互选择。
被脚本调用（非终端）且没有任何选择时，不会链接任何东西，并以退出码 2 退出。
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import catalog  # noqa: E402
from _common import (  # noqa: E402
    ConfigError, SKILLS_DIR, add_backup, agent_installed, backup_entry, expand_path, find_backup, is_link,
    link_dir, link_status, list_skills, load_agents, load_local, manual_hint, path_key, points_into,
    python_cmd, remove_backup, remove_link, restore_entry, same_path, save_local, setup_console,
    skill_agents, split_dirs, stale_links,
)
import lint_bot  # noqa: E402

Target = Tuple[str, Path]  # (显示名称, 技能目录)
STATUS_TEXT = {"linked": "已链接", "missing": "未链接", "broken": "断链", "occupied": "被占用"}


class UsageError(Exception):
    pass


# ---------------------------------------------------------------- 选择解析
def split_names(values: Sequence[str]) -> List[str]:
    out: List[str] = []
    for v in values:
        for part in _common.DIR_SPLIT_RE.split(v or ""):
            part = part.strip().lower()
            if part and part not in out:
                out.append(part)
    return out


def resolve_agents(
    tokens: Sequence[str],
    registry: Dict[str, Dict[str, Any]],
    full_registry: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[str]:
    names: List[str] = []
    for t in tokens:
        if t in registry:
            if t not in names:
                names.append(t)
        elif full_registry and t in full_registry:
            raise UsageError(
                f"智能体 {t} 未配置 skills_dir，不支持技能目录链接（不支持技能的工具可在规则文件中直接引用 workspace/bots/<role>/SOUL.md）"
            )
        else:
            raise UsageError(f"未知的智能体：{t}。可选：{', '.join(registry)}。"
                             f"按范围选择请用 --agents-detected / --agents-all / --agents-none；"
                             f"新智能体请加到 workspace/agents.json，或用 --dir 直接指定目录")
    return names


def build_targets(agent_names: Sequence[str], dirs: Sequence[str],
                  registry: Dict[str, Dict[str, str]]) -> List[Target]:
    targets: List[Target] = []
    seen = set()
    for n in agent_names:
        p = expand_path(registry[n]["skills_dir"])
        if path_key(p) not in seen:
            seen.add(path_key(p))
            targets.append((registry[n]["label"], p))
    for d in dirs:
        p = expand_path(d)
        if path_key(p) not in seen:
            seen.add(path_key(p))
            targets.append((f"自定义 {d}", p))
    return targets


def resolve_skills(tokens: Sequence[str], available: List[Path], *, allow_deleted: bool = False) -> List[Path]:
    if not tokens:
        return available
    by_name = {p.name: p for p in available}
    unknown = [t for t in tokens if t not in by_name]
    if unknown and not allow_deleted:
        raise UsageError(f"未知的技能：{', '.join(unknown)}。可选：{', '.join(by_name) or '（无）'}")
    return [by_name[t] for t in tokens if t in by_name]


# ---------------------------------------------------------------- 状态展示
def target_summary(target: Path, skills: List[Path]) -> str:
    counts: Dict[str, int] = {}
    for s in skills:
        st = link_status(s, target / s.name)
        counts[st] = counts.get(st, 0) + 1
    if not skills:
        return "无可链接技能"
    parts = [f"已链接 {counts.get('linked', 0)}/{len(skills)}"]
    for k in ("broken", "occupied"):
        if counts.get(k):
            parts.append(f"{STATUS_TEXT[k]} {counts[k]}")
    return "，".join(parts)


def print_status(targets: List[Target], skills: List[Path], *, include_stale: bool) -> None:
    names = [s.name for s in skills]
    for label, t in targets:
        print(f"[{label}] {t}")
        if not t.exists():
            print("    （目录不存在）")
        for s in skills:
            print(f"    {STATUS_TEXT[link_status(s, t / s.name)]:<4} {s.name}")
        if include_stale:
            for st in stale_links(t, names):
                hint = "可用 --prune 补链并清理" if prunable_link(st) else "请手动检查目标，--prune 会保留"
                print(f"    残留断链 {st.name}（{hint}）")


def print_registry(registry: Dict[str, Dict[str, str]], skills: List[Path]) -> List[str]:
    order = list(registry)
    print("可选的智能体（来自 workspace/agents.json）：")
    for i, n in enumerate(order, 1):
        info = registry[n]
        p = expand_path(info["skills_dir"])
        inst = "已安装" if agent_installed(info) else "未安装"
        print(f"  {i}. {info['label']:<12} {n:<12} {inst}  {target_summary(p, skills):<12}  {info['skills_dir']}")
    return order


# ---------------------------------------------------------------- 交互
def ask(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:
        raise KeyboardInterrupt


def interactive_select(registry: Dict[str, Dict[str, Any]], skills: List[Path],
                       saved: Dict, full_registry: Optional[Dict[str, Dict[str, Any]]] = None) -> Tuple[List[str], List[str]]:
    order = print_registry(registry, skills)
    saved_agents = [a for a in saved.get("agents", []) if a in registry]
    saved_dirs = list(saved.get("dirs", []))
    hint = f"，直接回车沿用已保存的：{','.join(saved_agents) or '（无）'}" if saved else ""
    while True:
        raw = ask(f"\n选择智能体：输入编号或名称（如 1,3），或 * 全部 / + 已安装 / - 不选{hint}\n> ").strip()
        if not raw and saved:
            agents = saved_agents
            break
        if not raw:
            print("请输入选择（不想链接任何智能体请输入 -）")
            continue
        if raw == "-":
            agents = []
            break
        tokens: Optional[List[str]] = []
        picked_all = False
        picked_detected = False
        for part in split_names([raw]):
            if part == "*":
                picked_all = True
            elif part == "+":
                picked_detected = True
            elif part == "-":
                print("“-”（不选）不能与其他选项同时输入")
                tokens = None
                break
            elif part.isdigit():
                idx = int(part)
                if not 1 <= idx <= len(order):
                    print(f"编号 {idx} 超出范围")
                    tokens = None
                    break
                assert tokens is not None
                tokens.append(order[idx - 1])
            else:
                assert tokens is not None
                tokens.append(part)
        if tokens is None:
            continue
        try:
            agents = []
            if picked_all:
                agents.extend(order)
            elif picked_detected:
                agents.extend(n for n, info in registry.items() if agent_installed(info))
            for n in resolve_agents(tokens, registry, full_registry):
                if n not in agents:
                    agents.append(n)
            break
        except UsageError as exc:
            print(exc)
    dir_hint = f"直接回车沿用：{', '.join(saved_dirs)}；输入 - 清空" if saved_dirs else "直接回车跳过"
    raw = ask(f"\n自定义技能目录（多个用逗号分隔，如 ~/.qoder/skills, ~/.doubao/skills；{dir_hint}）\n> ").strip()
    if raw == "-":
        dirs: List[str] = []
    elif not raw:
        dirs = saved_dirs
    else:
        dirs = split_dirs([raw])
    return agents, dirs


def confirm(prompt: str) -> bool:
    return ask(f"{prompt} [y/N] ").strip().lower() in ("y", "yes", "是")


# ---------------------------------------------------------------- 计划与执行
def _load_link_state() -> Dict:
    if is_link(_common.LOCAL_FILE):
        raise ConfigError("local.json 不能是链接。")
    local = load_local()
    links = local.get("installed_links", [])
    if not isinstance(links, list) or any(
        not isinstance(s, str) or not Path(s).is_absolute() or "\0" in s for s in links
    ):
        raise ConfigError("local.json 中的 installed_links 必须是绝对路径列表。")
    return local


def _record_link(local: Dict, dst: Path, *, installed: bool = True) -> None:
    """只记录实际创建的入口。--save 单独控制后续补链的范围。"""
    links = set(local.get("installed_links", []))
    if installed:
        links.add(path_key(dst))
    else:
        links.discard(path_key(dst))
    if links:
        local["installed_links"] = sorted(links)
    else:
        local.pop("installed_links", None)


def prunable_link(dst: Path) -> bool:
    """只识别同名直接断链，保留别名、外部链接和源目录仍在的链接。"""
    target = _common.link_target(dst)
    if target != path_key(SKILLS_DIR / dst.name):
        return False
    try:
        os.lstat(target)
    except FileNotFoundError:
        return not dst.exists()
    except OSError:
        pass  # 无权访问等情况不能视作已删除。
    return False


def plan_actions(targets: List[Target], skills: List[Path], unlink: bool,
                 local: Optional[Dict] = None, *, include_stale: bool = False,
                 prune: Optional[Sequence[str]] = None) -> List[Tuple[str, Path, Path, str]]:
    """prune 为 None 时不清理，空列表处理全部技能，否则仅清理指定名称。"""
    local = local if local is not None else {}
    actions = []
    names = [s.name for s in skills]
    for label, t in targets:
        for s in skills:
            dst = t / s.name
            st = link_status(s, dst)
            record = find_backup(local, dst)
            if unlink:
                if is_link(dst) and points_into(dst, SKILLS_DIR):
                    actions.append(("unlink", s, dst, label))
                    if record:
                        actions.append(("restore", Path(record["backup"]), dst, f"{label}：还原备份"))
                elif st == "missing" and record:
                    actions.append(("restore", Path(record["backup"]), dst, f"{label}：还原备份"))
                elif st != "missing":
                    actions.append(("skip", s, dst, f"{label}：不是指向本仓库的链接，保留"))
                    if record:
                        actions.append(("restore", Path(record["backup"]), dst, f"{label}：尝试还原备份"))
            else:
                if st == "missing":
                    actions.append(("link", s, dst, label))
                elif st == "linked":
                    actions.append(("skip", s, dst, f"{label}：已链接"))
                elif prune is None and st == "broken" and is_link(dst) and points_into(dst, SKILLS_DIR):
                    actions.append(("relink", s, dst, f"{label}：修复指向本仓库的断链"))
                else:
                    actions.append(("conflict", s, dst, f"{label}：同名已存在（{STATUS_TEXT[st]}）"))
        if unlink and include_stale:
            for st_link in stale_links(t, names):
                actions.append(("unlink", st_link, st_link, f"{label}：残留断链"))
        elif prune is not None:
            for link in stale_links(t, names):
                if (not prune or link.name in prune) and prunable_link(link):
                    actions.append(("prune", link, link, f"{label}：已删除技能的残留断链"))
    return actions


def resolve_conflicts(actions, backup_conflicts: bool, interactive: bool, dry_run: bool):
    """把 conflict 动作转成 backup（备份后链接）或 skip。"""
    out = []
    for act, src, dst, note in actions:
        if act != "conflict":
            out.append((act, src, dst, note))
            continue
        bdir = _common.backup_dir_for(dst.parent)
        if backup_conflicts:
            out.append(("backup", src, dst, f"{note}，先备份到 {bdir}"))
        elif interactive and not dry_run:
            if confirm(f"\n{dst} 已存在（{note}）。备份到 {bdir} 后再链接？"):
                out.append(("backup", src, dst, f"{note}，先备份到 {bdir}"))
            else:
                out.append(("skip", src, dst, f"{note}，你选择不覆盖"))
        else:
            out.append(("skip", src, dst, f"{note}，不覆盖（加 --backup-conflicts 可备份后链接）"))
    return out


def print_plan(actions) -> int:
    verb = {"link": "链接", "relink": "修复", "unlink": "撤销", "skip": "跳过", "conflict": "冲突",
            "backup": "备份并链接", "restore": "还原", "prune": "清理"}
    todo = 0
    for act, src, dst, note in actions:
        if act not in ("skip", "conflict"):
            todo += 1
        arrow = f"  ← {src}" if act in ("link", "relink", "backup", "restore") else ""
        print(f"  {verb[act]}  {dst}{arrow}  （{note}）")
    return todo


def _report_link(status: str, src: Path, dst: Path, local: Dict) -> bool:
    if status in ("symlink", "junction"):
        _record_link(local, dst)
        print(f"✓ {dst}" + ("（Junction）" if status == "junction" else ""))
        return True
    print(f"✗ {dst}：无法创建链接。{manual_hint(src, dst)}")
    return False


def execute(actions, local: Optional[Dict] = None) -> bool:
    local = local if local is not None else {}
    ok = True
    for act, src, dst, _note in actions:
        try:
            if act == "link":
                ok = _report_link(link_dir(src, dst), src, dst, local) and ok
            elif act == "backup":
                bak = backup_entry(dst)
                add_backup(local, dst.absolute(), bak.absolute())
                print(f"✓ 已备份 {dst} -> {bak}")
                if not _report_link(link_dir(src, dst), src, dst, local):
                    if restore_entry(bak, dst) == "restored":
                        remove_backup(local, dst)
                        print(f"  已还原备份 {bak} -> {dst}")
                    ok = False
            elif act == "relink":
                remove_link(dst)
                status = link_dir(src, dst)
                _record_link(local, dst, installed=status in ("symlink", "junction"))
                print(f"✓ 已修复 {dst}" if status in ("symlink", "junction") else f"✗ 修复失败 {dst}")
                ok = ok and status in ("symlink", "junction")
            elif act == "unlink":
                remove_link(dst)
                _record_link(local, dst, installed=False)
                print(f"✓ 已撤销 {dst}")
            elif act == "prune":
                if prunable_link(dst):
                    remove_link(dst)
                    _record_link(local, dst, installed=False)
                    print(f"✓ 已清理残留断链 {dst}")
                else:
                    print(f"! {dst} 状态已改变，跳过清理")
            elif act == "restore":
                result = restore_entry(src, dst)
                if result == "restored":
                    remove_backup(local, dst)
                    _record_link(local, dst, installed=False)
                    print(f"✓ 已还原 {src} -> {dst}")
                elif result == "occupied":
                    print(f"! {dst} 已被其他内容占用，未还原；备份仍在 {src}")
                else:
                    remove_backup(local, dst)
                    print(f"! 备份已丢失：{src}（已从清单中移除）")
        except OSError as exc:
            print(f"✗ {dst}：{exc}")
            ok = False
    return ok


def _execute_and_save(actions, local: Dict) -> bool:
    before = local.copy()
    ok = execute(actions, local)
    if local != before:
        save_local(local)
    return ok


def _uninstall_backups(local: Dict) -> Dict[Path, Path]:
    """只允许移动脚本为该入口保留的同名冲突备份。"""
    records = _common.get_backups(local)
    if records != local.get("link_backups", []):
        raise ConfigError("请核对 local.json 中的 link_backups 记录。")
    backups = {}
    for record in records:
        if any(not isinstance(record[k], str) or "\0" in record[k] for k in ("original", "backup")):
            raise ConfigError("请核对 local.json 中的冲突备份路径。")
        dst = Path(path_key(Path(record["original"])))
        backup = Path(path_key(Path(record["backup"])))
        if (path_key(backup.parent) != path_key(_common.backup_dir_for(dst.parent))
                or dst in backups or is_link(backup.parent)
                or not (backup.name == dst.name or backup.name.startswith(dst.name + "."))):
            raise ConfigError(f"冲突备份路径异常，请核对 local.json：{dst}")
        backups[dst] = backup
    return backups


def uninstall_links(*, dry_run: bool) -> bool:
    """撤销本仓库的同名直接链接，恢复冲突备份并停止自动补链。"""
    local = _load_link_state()
    before = local.copy()
    destinations = {Path(s) for s in local.get("installed_links", [])}
    backups = _uninstall_backups(local)
    ok = True
    for dst in sorted(destinations.union(backups)):
        try:
            backup = backups.get(dst)
            direct = dst in destinations and _common.link_target(dst) == path_key(SKILLS_DIR / dst.name)
            if backup and not os.path.lexists(backup):
                print(f"  ! 未找到冲突备份，保留入口和记录 {backup}")
                ok = False
                continue
            if direct:
                print(f"  撤销技能链接 {dst}")
                if not dry_run:
                    remove_link(dst)
            elif os.path.lexists(dst):
                print(f"  保留 {dst}（入口已被替换）")
                if backup:
                    print(f"  ! 原位置已被占用，保留备份 {backup}")
                    ok = False
                    continue
            if not dry_run:
                _record_link(local, dst, installed=False)
            if backup:
                print(f"  还原冲突备份 {backup} → {dst}")
                if not dry_run:
                    if restore_entry(backup, dst) != "restored":
                        raise OSError(f"未能还原备份，保留记录 {backup}")
                    remove_backup(local, dst)
        except OSError as exc:
            print(f"  ✗ {dst}：{exc}")
            ok = False

    if "link_skills" in local:
        print("  清除本机自动补链选择")
        local.pop("link_skills")
    if not dry_run and local != before:
        save_local(local)
    return ok


# ---------------------------------------------------------------- 主流程
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="link_skills.py",
        allow_abbrev=False,
        description="把仓库技能链接到各 AI 智能体的技能目录",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("\n\n", 1)[1] if __doc__ else None,
    )
    ap.add_argument("--agents", action="append", default=[], metavar="LIST",
                    help="要链接的智能体名称（来自 workspace/agents.json），逗号分隔")
    ap.add_argument("--agents-detected", action="store_true", help="选择所有检测到已安装的智能体")
    ap.add_argument("--agents-all", action="store_true", help="选择 workspace/agents.json 中的全部智能体")
    ap.add_argument("--agents-none", action="store_true", help="不选择任何注册表中的智能体（如仅链接 --dir）")
    ap.add_argument("--exclude", action="append", default=[], metavar="LIST", help="从选择中排除的智能体")
    ap.add_argument("--dir", action="append", default=[], metavar="DIRS",
                    help="自定义技能目录，可重复；一个值内可用 , ， ; ； 分隔多个目录")
    ap.add_argument("--skills", action="append", default=[], metavar="LIST", help="只处理这些技能（默认全部）")
    ap.add_argument("--save", action="store_true", help="把本次选择保存为本机默认（local.json）")
    ap.add_argument("--saved", action="store_true", help="使用本机保存的选择")
    ap.add_argument("--list", action="store_true", help="只显示链接状态或 --adopt 收编候选，不修改文件")
    ap.add_argument("--dry-run", action="store_true", help="只显示将要执行的操作")
    ap.add_argument("--unlink", action="store_true", help="撤销链接（只删除指向本仓库的链接），并还原对应备份")
    ap.add_argument("--prune", action="store_true", help="补链并清理已删除技能的同名断链，保留冲突和备份")
    ap.add_argument("--backup-conflicts", action="store_true",
                    help="同名冲突时先把原有目录备份到 __<技能目录名>.bak/ 再链接（非交互环境需要显式指定）")
    ap.add_argument("--adopt", nargs="*", default=None, metavar="SKILL_OR_PATH",
                    help="把本地已安装的技能收编进仓库 workspace/skills/（不传值时自动扫描供勾选；可传技能名或目录路径）")
    ap.add_argument("--force", action="store_true",
                    help="配合 --adopt：本仓库 workspace/skills/ 中已有同名技能时，允许用本地版本覆盖")
    ap.add_argument("-y", "--yes", action="store_true", help="交互模式下跳过确认")
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    setup_console()
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (ConfigError, OSError, UsageError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已取消，未做任何改动。")
        return 130


def run(args) -> int:
    _common.check_workspace(SKILLS_DIR.parent.parent)
    if is_link(SKILLS_DIR):
        raise ConfigError("workspace/skills 必须是仓库内的真实目录，不能是链接")
    full_registry = load_agents()
    registry = skill_agents(full_registry)
    local = _load_link_state()
    saved = local.get("link_skills") or {}
    if args.prune and (args.unlink or args.adopt is not None or args.backup_conflicts):
        raise UsageError("--prune 不能与 --unlink、--adopt 或 --backup-conflicts 同时使用")
    if args.force and args.adopt is None:
        raise UsageError("--force 需要配合 --adopt 使用")
    if args.adopt is not None:
        if args.unlink:
            raise UsageError("--adopt 不能与 --unlink 同时使用")
        if args.save:
            raise UsageError("--adopt 不能与 --save 同时使用（收编并同步到本机已保存目标请用 --saved）")
        if args.skills:
            hint = ",".join(split_adopt_tokens(args.skills))
            raise UsageError(f"--adopt 模式下请直接把技能名写在 --adopt 后面，例如：--adopt {hint}")
        return run_adopt(args, registry, full_registry, local, saved)

    available = list_skills()
    skill_tokens = split_names(args.skills)
    if args.skills and not skill_tokens:
        raise UsageError("--skills 不能为空，请指定技能名。需要处理全部技能时请省略 --skills")
    skills = resolve_skills(skill_tokens, available, allow_deleted=args.prune)

    cli_dirs = split_dirs(args.dir)
    agent_tokens = split_names(args.agents)
    exclude = resolve_agents(split_names(args.exclude), registry, full_registry) if args.exclude else []
    if args.agents_none and (agent_tokens or args.agents_all or args.agents_detected or exclude):
        raise UsageError("--agents-none 不能与 --agents / --agents-detected / --agents-all / --exclude 同时使用")
    explicit = bool(
        agent_tokens or args.agents_all or args.agents_detected or args.agents_none or cli_dirs or exclude
    )
    interactive = sys.stdin.isatty() and sys.stdout.isatty()

    if args.list and not explicit and not args.saved:
        agent_names = list(registry)
        targets = build_targets(agent_names, saved.get("dirs", []), registry)
        print_status(targets, skills, include_stale=not skill_tokens)
        return 0

    used_interactive = False
    if explicit:
        if args.agents_none:
            base_names: List[str] = []
        else:
            base_names = []
            if args.agents_all:
                base_names.extend(registry)
            elif args.agents_detected or (exclude and not agent_tokens):
                base_names.extend(n for n, info in registry.items() if agent_installed(info))
            for n in resolve_agents(agent_tokens, registry, full_registry):
                if n not in base_names:
                    base_names.append(n)
        agent_names = [n for n in base_names if n not in exclude]
        dirs = cli_dirs
    elif args.saved or (saved and not interactive):
        if not saved:
            raise UsageError(f"本机还没有保存过选择（{_common.LOCAL_FILE.name}），请先用 --save 保存")
        if not isinstance(saved, dict):
            raise UsageError("local.json 中的 link_skills 应为对象")
        for field in ("agents", "dirs", "skills"):
            items = saved.get(field, [])
            if not isinstance(items, list) or any(not isinstance(i, str) or not i.strip() for i in items):
                raise UsageError(f"local.json 中的 link_skills.{field} 应为非空字符串组成的列表")
        agent_names = [n for n in saved.get("agents", []) if n in registry]
        dirs = list(saved.get("dirs", []))
        if not skill_tokens and saved.get("skills"):
            skill_tokens = split_names(saved["skills"])
            if not skill_tokens:
                raise UsageError("local.json 中保存的技能筛选无效")
            skills = resolve_skills(skill_tokens, available, allow_deleted=args.prune)
        print(f"使用本机保存的选择：智能体 {','.join(agent_names) or '（无）'}；自定义目录 {', '.join(dirs) or '无'}")
    elif interactive:
        agent_names, dirs = interactive_select(registry, skills, saved, full_registry)
        used_interactive = True
    else:
        print_registry(registry, skills)
        py = python_cmd()
        print(f"""
未指定要链接到哪里，未做任何改动。示例：
  {py} scripts/link_skills.py --agents claude,codex
  {py} scripts/link_skills.py --agents-detected --exclude codex
  {py} scripts/link_skills.py --dir "~/.qoder/skills, ~/.doubao/skills"
  加 --save 可保存为本机默认，之后可用 --saved 复用""", file=sys.stderr)
        return 2

    targets = build_targets(agent_names, dirs, registry)
    if args.list:
        print_status(targets, skills, include_stale=not skill_tokens)
        return 0
    if not targets:
        print("没有选择任何目标，未做任何改动。")
        if args.dry_run:
            return 0
        if args.save or (used_interactive and confirm("保存“不链接任何目录”为本机默认？")):
            persist(local, agent_names, dirs, skill_tokens)
        return 0

    actions = plan_actions(targets, skills, args.unlink, local, include_stale=not skill_tokens,
                           prune=skill_tokens if args.prune else None)
    if not args.unlink:
        actions = resolve_conflicts(actions, args.backup_conflicts, interactive and not args.prune, args.dry_run)
    print("\n将执行：" if not args.dry_run else "\n预览（--dry-run，不做任何改动）：")
    todo = print_plan(actions)
    if args.dry_run:
        return 0
    if todo == 0:
        print("没有需要执行的操作。")
        ok = True
    else:
        if used_interactive and not args.yes and not confirm("\n确认执行？"):
            print("已取消，未做任何改动。")
            return 1
        print()
        ok = _execute_and_save(actions, local)

    if args.save or (used_interactive and not args.unlink and confirm("\n保存这次的选择为本机默认（local.json）？")):
        persist(local, agent_names, dirs, skill_tokens)
    return 0 if ok else 1


def persist(local: Dict, agent_names: List[str], dirs: List[str], skills_arg: List[str]) -> None:
    local["link_skills"] = {"agents": list(agent_names), "dirs": list(dirs), "skills": split_names(skills_arg)}
    save_local(local)
    print(f"✓ 已保存到 {_common.LOCAL_FILE.name}（仅本机，不会提交到 Git）")


# ================================================================ 本地技能收编（--adopt）
AdoptItem = Tuple[str, Path, str, bool]  # (来源标签, 源技能目录, 类型说明, 原位是否替换为软链)
SKILL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def split_adopt_tokens(values: Sequence[str]) -> List[str]:
    out: List[str] = []
    for v in values:
        for part in _common.DIR_SPLIT_RE.split(v or ""):
            part = part.strip().strip("\"'“”‘’").strip()
            if part and part not in out:
                out.append(part)
    return out


def discover_local_skills(scan_targets: Sequence[Target]) -> List[AdoptItem]:
    """扫描各智能体技能目录中尚未指向本仓库的本地技能。"""
    found: List[AdoptItem] = []
    seen_paths: Set[str] = set()
    for label, t in scan_targets:
        if not t.is_dir():
            continue
        for child in sorted(t.iterdir()):
            if child.name.startswith(("_", ".")):
                continue
            if is_link(child) and points_into(child, SKILLS_DIR):
                continue
            if not os.path.exists(str(child)) or not child.is_dir() or not (child / "SKILL.md").is_file():
                continue
            if same_path(child, SKILLS_DIR / child.name):
                continue
            key = path_key(child)
            if key not in seen_paths:
                seen_paths.add(key)
                kind = "外部链接" if is_link(child) else "本地目录"
                found.append((label, child, kind, True))
    return found


def _looks_like_path(tok: str) -> bool:
    if "/" in tok or "\\" in tok or tok.startswith(("~", "～", ".")):
        return True
    p = expand_path(tok)
    return p.is_dir() and (p / "SKILL.md").is_file()


def _is_skill_container(parent: Path, known_target_keys: Set[str]) -> bool:
    return path_key(parent) in known_target_keys or parent.name.lower() == "skills"


def _copy_skill_tree(src: Path, dst: Optional[Path]) -> bool:
    """仅解析技能入口。dst 为 None 时只检查，返回是否发现 Git 元数据。"""
    def fail_on_walk_error(exc: OSError) -> None:
        # 默认跳过不可读目录会导致漏拷文件，随后原目录却被链接替换。
        raise exc

    real_src = Path(os.path.realpath(str(src)))
    had_git = False
    for root, dirs, files in os.walk(real_src, followlinks=False, onerror=fail_on_walk_error):
        folder = Path(root)
        # 不跟随或静默跳过内部链接。前者可能带入外部文件，后者会在替换原目录时丢失入口。
        for name in dirs + files:
            if is_link(folder / name):
                raise OSError(f"技能内部含有链接 {folder / name}，请核对并换成普通文件或目录后再收编。")
        if ".git" in dirs or ".git" in files:
            had_git = True
        dirs[:] = [name for name in dirs if name not in (".git", "__pycache__")]
        if dst is None:
            continue
        target_root = dst / folder.relative_to(real_src)
        target_root.mkdir(parents=True, exist_ok=True)
        for name in files:
            if name not in (".git", ".DS_Store") and not name.endswith(".pyc"):
                shutil.copy2(folder / name, target_root / name)

    return had_git


def print_adopt_candidates(candidates: Sequence[AdoptItem], force: bool) -> None:
    print("发现以下尚未纳入本仓库的本地技能：")
    for i, (label, p, kind, _replace) in enumerate(candidates, 1):
        conflict = (SKILLS_DIR / p.name).exists()
        extra = ""
        if conflict:
            extra = "，将覆盖仓库同名技能" if force else "，仓库已有同名（加 --force 可覆盖）"
        print(f"  {i}. {p.name:<26} [{label}]  {p}（{kind}{extra}）")


def interactive_select_adopt(candidates: Sequence[AdoptItem], force: bool) -> List[AdoptItem]:
    print_adopt_candidates(candidates, force)
    while True:
        raw = ask("\n选择要收编的技能：输入编号或技能名（如 1,2），* 全选可收编项，直接回车取消\n> ").strip()
        if not raw or raw == "-":
            return []
        tokens = split_adopt_tokens([raw])
        if "*" in tokens:
            if len(tokens) > 1:
                print("“*”（全选）不能与其他选项同时输入")
                continue
            chosen = [c for c in candidates if force or not (SKILLS_DIR / c[1].name).exists()]
            skipped = len(candidates) - len(chosen)
            if skipped:
                print(f"  （已自动跳过 {skipped} 个仓库同名技能；如需覆盖请加 --force）")
            return chosen

        picked: List[AdoptItem] = []
        seen_keys: Set[str] = set()
        ok = True
        for tok in tokens:
            if tok.isdigit():
                idx = int(tok)
                if not 1 <= idx <= len(candidates):
                    print(f"编号 {idx} 超出范围（1～{len(candidates)}）")
                    ok = False
                    break
                matches = [candidates[idx - 1]]
            else:
                matches = [c for c in candidates if c[1].name.lower() == tok.lower()]
                if not matches:
                    print(f"未找到技能：{tok}")
                    ok = False
                    break
                if len(matches) > 1:
                    print(f"技能 {tok} 出现在多个目录，请改输对应的编号")
                    ok = False
                    break
            item = matches[0]
            key = path_key(item[1])
            if key not in seen_keys:
                seen_keys.add(key)
                picked.append(item)
        if ok:
            return picked


def resolve_adopt_items(
    raw_tokens: Sequence[str],
    candidates: Sequence[AdoptItem],
    known_target_keys: Set[str],
) -> List[AdoptItem]:
    items: List[AdoptItem] = []
    seen_src: Set[str] = set()
    skills_real = os.path.normcase(os.path.realpath(str(SKILLS_DIR)))
    cwd_abs = os.path.normcase(os.path.abspath(os.getcwd()))
    cwd_real = os.path.normcase(os.path.realpath(os.getcwd()))

    for tok in raw_tokens:
        if _looks_like_path(tok):
            p = Path(os.path.abspath(str(expand_path(tok))))
            if not os.path.lexists(str(p)):
                raise UsageError(f"找不到路径：{tok}")
            if not os.path.exists(str(p)):
                raise UsageError(f"路径是断链，目标不存在：{tok}")
            if (is_link(p) and points_into(p, SKILLS_DIR)) or same_path(p, SKILLS_DIR / p.name):
                print(f"✓ {p} 已在本仓库 workspace/skills/{p.name} 中，无需重复收编")
                continue
            p_real = os.path.normcase(os.path.realpath(str(p)))
            if p_real == skills_real or p_real.startswith(skills_real + os.sep):
                raise UsageError(f"{p} 已位于本仓库 workspace/skills/ 目录内，无需收编")
            if not p.is_dir() or not (p / "SKILL.md").is_file():
                raise UsageError(f"{p} 不是有效的技能目录（缺少 SKILL.md）")
            replace_link = _is_skill_container(p.parent, known_target_keys)
            if replace_link:
                p_abs = os.path.normcase(str(p))
                in_cwd = cwd_abs == p_abs or cwd_abs.startswith(p_abs + os.sep)
                in_real_cwd = not is_link(p) and (cwd_real == p_real or cwd_real.startswith(p_real + os.sep))
                if in_cwd or in_real_cwd:
                    raise UsageError(
                        f"当前终端工作目录位于待收编的技能目录 {p} 内，请先 cd 到其他目录（如仓库根目录）再执行"
                    )
            kind = "外部链接" if is_link(p) else "本地目录"
            item: AdoptItem = (f"路径 {tok}", p, kind, replace_link)
        else:
            matches = [c for c in candidates if c[1].name.lower() == tok.lower()]
            if not matches:
                if (SKILLS_DIR / tok).is_dir():
                    print(f"✓ 技能 {tok} 已在本仓库 workspace/skills/{tok} 中，无需重复收编")
                    continue
                raise UsageError(
                    f"未在已安装的智能体目录中找到技能：{tok}（可直接传完整目录路径，如 --adopt ~/.qoder/skills/{tok}）"
                )
            if len(matches) > 1:
                locs = "、".join(f"{m[0]}({m[1]})" for m in matches)
                raise UsageError(
                    f"在多个目录中都发现了独立的 {tok}：{locs}。请加 --agents <名称> 指定以哪个为准，或直接传完整路径"
                )
            item = matches[0]

        skey = path_key(item[1])
        if skey not in seen_src:
            seen_src.add(skey)
            items.append(item)

    return items


def _validate_adopt_names(items: Sequence[AdoptItem]) -> None:
    """交互选择与指定路径共用同一检查，任何来源都不能互相覆盖。"""
    seen_names: Set[str] = set()
    for _label, p, _kind, _rep in items:
        if not SKILL_NAME_RE.fullmatch(p.name):
            raise UsageError(f"技能目录名不合法：{p.name}（不能以 _ 开头，且只含字母、数字、.、_、-）")
        low = p.name.lower()
        if low in seen_names:
            raise UsageError(f"同一次收编中包含重名技能：{p.name}。请只选择一个来源。")
        seen_names.add(low)


def _cleanup_temp_backup(bak: Path) -> None:
    """收编建链成功后清理瞬时事务备份，避免长期占用 __skills.bak 或被 --unlink 误当冲突还原旧快照。"""
    try:
        if is_link(bak):
            remove_link(bak)
        elif os.path.lexists(str(bak)):
            shutil.rmtree(str(bak))
        bdir = bak.parent
        if bdir.is_dir() and not any(bdir.iterdir()):
            bdir.rmdir()
    except OSError:
        pass


def execute_adopt(items: Sequence[AdoptItem], force: bool, dry_run: bool, local: Dict) -> Tuple[bool, List[Path]]:
    """执行技能收编。返回 (是否全部成功, 成功收编的仓库技能目录列表)。"""
    adopted: List[Path] = []
    ok = True
    if not dry_run:
        SKILLS_DIR.mkdir(parents=True, exist_ok=True)

    for label, src, kind, replace_link in items:
        name = src.name
        repo_dst = SKILLS_DIR / name
        conflict = repo_dst.exists()
        if conflict and not force:
            print(f"  跳过 {src}：本仓库已存在 workspace/skills/{name}（如需用本地版本覆盖，请加 --force）")
            continue

        action_label = "覆盖收编" if conflict else "收编"
        link_note = "原位置无缝替换为软链接" if replace_link else "保留原目录不变"
        if dry_run:
            _copy_skill_tree(src, None)
            print(f"  {action_label}  {src}（{label}，{kind}） → {repo_dst}  （{link_note}）")
            continue

        tmp_dst = SKILLS_DIR / f".adopt_tmp_{name}_{os.getpid()}"
        old_repo = SKILLS_DIR / f".adopt_old_{name}_{os.getpid()}"
        if tmp_dst.exists():
            shutil.rmtree(str(tmp_dst))
        if old_repo.exists():
            shutil.rmtree(str(old_repo))

        try:
            had_git = _copy_skill_tree(src, tmp_dst)
            if conflict:
                os.rename(str(repo_dst), str(old_repo))
            os.rename(str(tmp_dst), str(repo_dst))
            if old_repo.exists():
                shutil.rmtree(str(old_repo), ignore_errors=True)
        except OSError as exc:
            if tmp_dst.exists():
                shutil.rmtree(str(tmp_dst), ignore_errors=True)
            if old_repo.exists() and not repo_dst.exists():
                os.rename(str(old_repo), str(repo_dst))
            print(f"✗ 收编 {src} 失败：{exc}")
            ok = False
            continue

        git_msg = "（已跳过 .git 目录或文件）" if had_git else ""
        print(f"✓ 已收编到 workspace/skills/{name}{git_msg}")

        if replace_link:
            try:
                bak = backup_entry(src)
                st = link_dir(repo_dst, src)
                if st in ("symlink", "junction") and same_path(src, repo_dst):
                    _record_link(local, src)
                    if had_git and not is_link(bak):
                        # 独立保留完整原目录，不登记为 --unlink 会自动还原的冲突备份。
                        print(f"  ✓ 已保留含 Git 元数据的原目录：{bak}（撤销链接时不会自动还原）")
                    else:
                        _cleanup_temp_backup(bak)
                    suffix = "（Junction）" if st == "junction" else ""
                    print(f"  ✓ 原位置已替换为软链接{suffix}：{src} -> {repo_dst}")
                else:
                    if is_link(src):
                        remove_link(src)
                    restore_entry(bak, src)
                    print(f"  ! 技能已收入 workspace/skills/{name}，但原位置创建软链接失败，已还原原目录。{manual_hint(repo_dst, src)}")
                    ok = False
            except OSError as exc:
                print(f"  ! 原位置替换为软链接失败：{exc}")
                ok = False

        adopted.append(repo_dst)
    return ok, adopted


def run_adopt(
    args,
    registry: Dict[str, Dict[str, Any]],
    full_registry: Dict[str, Dict[str, Any]],
    local: Dict,
    saved: Dict,
) -> int:
    cli_dirs = split_dirs(args.dir)
    agent_tokens = split_names(args.agents)
    exclude = resolve_agents(split_names(args.exclude), registry, full_registry) if args.exclude else []
    if args.agents_none and (agent_tokens or args.agents_all or args.agents_detected or exclude):
        raise UsageError("--agents-none 不能与 --agents / --agents-detected / --agents-all / --exclude 同时使用")

    explicit_scope = bool(
        agent_tokens or args.agents_all or args.agents_detected or args.agents_none or cli_dirs or exclude
    )
    if explicit_scope:
        if args.agents_none:
            scan_agents: List[str] = []
        else:
            scan_agents = []
            if args.agents_all:
                scan_agents.extend(registry)
            elif args.agents_detected or (exclude and not agent_tokens):
                scan_agents.extend(n for n, info in registry.items() if agent_installed(info))
            for n in resolve_agents(agent_tokens, registry, full_registry):
                if n not in scan_agents:
                    scan_agents.append(n)
            scan_agents = [n for n in scan_agents if n not in exclude]
        scan_dirs = cli_dirs
    else:
        scan_agents = [n for n, info in registry.items() if agent_installed(info)]
        for n in saved.get("agents", []):
            if n in registry and n not in scan_agents:
                scan_agents.append(n)
        scan_dirs = list(saved.get("dirs", []))

    scan_targets = build_targets(scan_agents, scan_dirs, registry)
    all_known_keys = {path_key(expand_path(info["skills_dir"])) for info in registry.values()} | {
        path_key(t) for _, t in scan_targets
    }
    candidates = discover_local_skills(scan_targets)
    raw_tokens = split_adopt_tokens(args.adopt)
    interactive = sys.stdin.isatty() and sys.stdout.isatty()

    if args.list:
        matches = resolve_adopt_items(raw_tokens, candidates, all_known_keys) if raw_tokens else candidates
        if matches:
            print_adopt_candidates(matches, args.force)
        elif not raw_tokens:
            print("未发现尚未纳入本仓库的本地技能。")
        return 0

    used_interactive = False
    if not raw_tokens:
        if not candidates:
            print("未发现尚未纳入本仓库的本地技能。")
            return 0
        if interactive:
            items = interactive_select_adopt(candidates, args.force)
            used_interactive = True
            if not items:
                print("已取消，未做任何改动。")
                return 0
        elif args.dry_run:
            items = candidates
        else:
            print_adopt_candidates(candidates, args.force)
            py = python_cmd()
            print(
                f"\n非交互环境下请指明要收编的技能名或路径，例如：\n"
                f"  {py} scripts/link_skills.py --adopt {candidates[0][1].name}",
                file=sys.stderr,
            )
            return 2
    else:
        items = resolve_adopt_items(raw_tokens, candidates, all_known_keys)
        if not items:
            return 0

    _validate_adopt_names(items)
    if args.dry_run:
        print("\n预览（--dry-run，不做任何改动）：")
        execute_adopt(items, args.force, True, local)
        return 0

    if used_interactive and not args.yes:
        print("\n将收编以下技能到本仓库 workspace/skills/：")
        for label, src, kind, _rep in items:
            tag = "（覆盖仓库同名技能）" if (SKILLS_DIR / src.name).exists() and args.force else ""
            print(f"  {src.name:<24} ← {src} [{label}，{kind}]{tag}")
        if not confirm("\n确认收编？"):
            print("已取消，未做任何改动。")
            return 1

    before = local.copy()
    ok, adopted = execute_adopt(items, args.force, False, local)
    if local != before:
        save_local(local)

    if not adopted:
        return 0 if ok else 1

    # 若同时指定了 --saved，顺手把刚收编的技能同步软链到本机保存的其他智能体目录
    if args.saved:
        if not saved:
            print(f"\n提示：本机尚未保存默认目标（{_common.LOCAL_FILE.name}），跳过 --saved 同步链接。")
        else:
            sync_agents = [n for n in saved.get("agents", []) if n in registry]
            sync_dirs = list(saved.get("dirs", []))
            sync_targets = build_targets(sync_agents, sync_dirs, registry)
            actions = plan_actions(sync_targets, adopted, False, local)
            actions = resolve_conflicts(actions, args.backup_conflicts, interactive, False)
            todo = sum(1 for act, *_ in actions if act not in ("skip", "conflict"))
            if todo:
                print("\n同步链接到本机保存的其他目标：")
                ok = _execute_and_save(actions, local) and ok

    # 即时对刚收编的技能做一次体检预警（不删除文件，提醒用户在 sync.py 前修正）
    print("\n收编后体检：")
    rep = lint_bot.Report()
    old_skills_dir = lint_bot.SKILLS_DIR
    try:
        lint_bot.SKILLS_DIR = SKILLS_DIR
        for skill_path in adopted:
            lint_bot.lint_skill(skill_path, rep)
    finally:
        lint_bot.SKILLS_DIR = old_skills_dir

    if ok and not rep.errors:
        catalog.refresh_index(SKILLS_DIR.parent.parent)
    py = python_cmd()
    names_str = ", ".join(p.name for p in adopted)
    print("\n下一步（上传技能到 Git）：")
    if rep.errors:
        print("  先按上方 ✗ 提示修正 workspace/skills/ 中的问题（如补全 SKILL.md frontmatter 或移除明文密钥）")
    elif saved and not args.saved:
        print(f"  可选（同步给本机保存的其他智能体）：{py} scripts/link_skills.py --saved")
    print(f"  预览全部技能改动：{py} scripts/sync.py --push --scope skills -n")
    print(f'  确认后上传：{py} scripts/sync.py --push --scope skills -m "feat(skills): add {names_str}"')
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
