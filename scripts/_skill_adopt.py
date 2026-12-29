"""本地技能发现与原子收编（_ls().py --adopt 子模块）。"""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import _common
import catalog
import lint_bot
from _common import (
    agent_installed, backup_entry, expand_path, is_link, link_dir, manual_hint, path_key, points_into_any,
    python_cmd, remove_link, restore_entry, same_path, save_local, skill_roots, split_dirs,
)


def _ls():
    return sys.modules.get("link_skills") or sys.modules["__main__"]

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


def _has_existing_skill(name: str, skills_dir: Path) -> Tuple[bool, bool]:
    """返回 (workspace 是否已存在, system 内置是否已存在)。"""
    ws_exists = (skills_dir / name).exists()
    sys_exists = any(r != skills_dir and (r / name).exists() for r in skill_roots(skills_dir))
    return ws_exists, sys_exists


def discover_local_skills(scan_targets: Sequence[Tuple[str, Path]]) -> List[AdoptItem]:
    """扫描各智能体技能目录中尚未指向本仓库（system/skills 或 workspace/skills）的本地技能。"""
    skills_dir = _ls().SKILLS_DIR
    roots = skill_roots(skills_dir)
    found: List[AdoptItem] = []
    seen_paths: Set[str] = set()
    for label, t in scan_targets:
        if not t.is_dir():
            continue
        for child in sorted(t.iterdir()):
            if child.name.startswith(("_", ".")):
                continue
            if is_link(child) and points_into_any(child, roots):
                continue
            if not os.path.exists(str(child)) or not child.is_dir() or not (child / "SKILL.md").is_file():
                continue
            if any(same_path(child, r / child.name) for r in roots):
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
    skills_dir = _ls().SKILLS_DIR
    print("发现以下尚未纳入本仓库的本地技能：")
    for i, (label, p, kind, _replace) in enumerate(candidates, 1):
        ws_conflict, sys_conflict = _has_existing_skill(p.name, skills_dir)
        extra = ""
        if ws_conflict:
            extra = "，将覆盖仓库同名技能" if force else "，仓库已有同名（加 --force 可覆盖）"
        elif sys_conflict:
            extra = "，将收编到 workspace/skills 覆盖内置同名技能" if force else "，系统内置已有同名（加 --force 可收编覆盖）"
        print(f"  {i}. {p.name:<26} [{label}]  {p}（{kind}{extra}）")


def interactive_select_adopt(candidates: Sequence[AdoptItem], force: bool) -> List[AdoptItem]:
    skills_dir = _ls().SKILLS_DIR
    print_adopt_candidates(candidates, force)
    while True:
        raw = _ls().ask("\n选择要收编的技能：输入编号或技能名（如 1,2），* 全选可收编项，直接回车取消\n> ").strip()
        if not raw or raw == "-":
            return []
        tokens = split_adopt_tokens([raw])
        if "*" in tokens:
            if len(tokens) > 1:
                print("“*”（全选）不能与其他选项同时输入")
                continue
            chosen = [c for c in candidates if force or not any(_has_existing_skill(c[1].name, skills_dir))]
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
    skills_dir = _ls().SKILLS_DIR
    roots = skill_roots(skills_dir)
    root_reals = [os.path.normcase(os.path.realpath(str(r))) for r in roots if r.exists()]
    skills_real = os.path.normcase(os.path.realpath(str(skills_dir)))
    if skills_real not in root_reals:
        root_reals.append(skills_real)
    cwd_abs = os.path.normcase(os.path.abspath(os.getcwd()))
    cwd_real = os.path.normcase(os.path.realpath(os.getcwd()))

    items: List[AdoptItem] = []
    seen_src: Set[str] = set()

    for tok in raw_tokens:
        if _looks_like_path(tok):
            p = Path(os.path.abspath(str(expand_path(tok))))
            if not os.path.lexists(str(p)):
                raise _ls().UsageError(f"找不到路径：{tok}")
            if not os.path.exists(str(p)):
                raise _ls().UsageError(f"路径是断链，目标不存在：{tok}")
            if (is_link(p) and points_into_any(p, roots)) or any(same_path(p, r / p.name) for r in roots):
                loc = "workspace/skills" if (skills_dir / p.name).exists() else "system/skills"
                print(f"✓ {p} 已在本仓库 {loc}/{p.name} 中，无需重复收编")
                continue
            p_real = os.path.normcase(os.path.realpath(str(p)))
            if any(p_real == r or p_real.startswith(r + os.sep) for r in root_reals):
                raise _ls().UsageError(f"{p} 已位于本仓库技能目录内，无需收编")
            if not p.is_dir() or not (p / "SKILL.md").is_file():
                raise _ls().UsageError(f"{p} 不是有效的技能目录（缺少 SKILL.md）")
            replace_link = _is_skill_container(p.parent, known_target_keys)
            if replace_link:
                p_abs = os.path.normcase(str(p))
                in_cwd = cwd_abs == p_abs or cwd_abs.startswith(p_abs + os.sep)
                in_real_cwd = not is_link(p) and (cwd_real == p_real or cwd_real.startswith(p_real + os.sep))
                if in_cwd or in_real_cwd:
                    raise _ls().UsageError(
                        f"当前终端工作目录位于待收编的技能目录 {p} 内，请先 cd 到其他目录（如仓库根目录）再执行"
                    )
            kind = "外部链接" if is_link(p) else "本地目录"
            item: AdoptItem = (f"路径 {tok}", p, kind, replace_link)
        else:
            matches = [c for c in candidates if c[1].name.lower() == tok.lower()]
            if not matches:
                if (skills_dir / tok).is_dir():
                    print(f"✓ 技能 {tok} 已在本仓库 workspace/skills/{tok} 中，无需重复收编")
                    continue
                if any(r != skills_dir and (r / tok).is_dir() for r in roots):
                    print(f"✓ 技能 {tok} 已在本仓库 system/skills/{tok} 中，无需重复收编")
                    continue
                raise _ls().UsageError(
                    f"未在已安装的智能体目录中找到技能：{tok}（可直接传完整目录路径，如 --adopt ~/.qoder/skills/{tok}）"
                )
            if len(matches) > 1:
                locs = "、".join(f"{m[0]}({m[1]})" for m in matches)
                raise _ls().UsageError(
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
            raise _ls().UsageError(f"技能目录名不合法：{p.name}（不能以 _ 开头，且只含字母、数字、.、_、-）")
        low = p.name.lower()
        if low in seen_names:
            raise _ls().UsageError(f"同一次收编中包含重名技能：{p.name}。请只选择一个来源。")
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
    skills_dir = _ls().SKILLS_DIR
    adopted: List[Path] = []
    ok = True
    if not dry_run:
        skills_dir.mkdir(parents=True, exist_ok=True)

    for label, src, kind, replace_link in items:
        name = src.name
        repo_dst = skills_dir / name
        ws_conflict, sys_conflict = _has_existing_skill(name, skills_dir)
        conflict = ws_conflict
        if (ws_conflict or sys_conflict) and not force:
            if ws_conflict:
                print(f"  跳过 {src}：本仓库已存在 workspace/skills/{name}（如需用本地版本覆盖，请加 --force）")
            else:
                print(f"  跳过 {src}：本仓库系统内置已存在 system/skills/{name}（如需收编到 workspace/skills/{name} 覆盖内置版本，请加 --force）")
            continue

        action_label = "覆盖收编" if (ws_conflict or sys_conflict) else "收编"
        link_note = "原位置无缝替换为软链接" if replace_link else "保留原目录不变"
        if dry_run:
            _copy_skill_tree(src, None)
            print(f"  {action_label}  {src}（{label}，{kind}） → {repo_dst}  （{link_note}）")
            continue

        tmp_dst = skills_dir / f".adopt_tmp_{name}_{os.getpid()}"
        old_repo = skills_dir / f".adopt_old_{name}_{os.getpid()}"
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
                    _ls()._record_link(local, src)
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
    skills_dir = _ls().SKILLS_DIR
    cli_dirs = split_dirs(args.dir)
    agent_tokens = _ls().split_names(args.agents)
    exclude = _ls().resolve_agents(_ls().split_names(args.exclude), registry, full_registry) if args.exclude else []
    if args.agents_none and (agent_tokens or args.agents_all or args.agents_detected or exclude):
        raise _ls().UsageError("--agents-none 不能与 --agents / --agents-detected / --agents-all / --exclude 同时使用")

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
            for n in _ls().resolve_agents(agent_tokens, registry, full_registry):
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

    scan_targets = _ls().build_targets(scan_agents, scan_dirs, registry)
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
            items = _ls().interactive_select_adopt(candidates, args.force)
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
                f"  {py} scripts/_ls().py --adopt {candidates[0][1].name}",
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
            tag = "（覆盖仓库同名技能）" if (skills_dir / src.name).exists() and args.force else ""
            print(f"  {src.name:<24} ← {src} [{label}，{kind}]{tag}")
        if not _ls().confirm("\n确认收编？"):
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
            sync_targets = _ls().build_targets(sync_agents, sync_dirs, registry)
            actions = _ls().plan_actions(sync_targets, adopted, False, local)
            actions = _ls().resolve_conflicts(actions, args.backup_conflicts, interactive, False)
            todo = sum(1 for act, *_ in actions if act not in ("skip", "conflict"))
            if todo:
                print("\n同步链接到本机保存的其他目标：")
                ok = _ls()._execute_and_save(actions, local) and ok

    # 即时对刚收编的技能做一次体检预警（不删除文件，提醒用户在 sync.py 前修正）
    print("\n收编后体检：")
    rep = lint_bot.Report()
    old_skills_dir = lint_bot.SKILLS_DIR
    try:
        lint_bot.SKILLS_DIR = skills_dir
        for skill_path in adopted:
            lint_bot.lint_skill(skill_path, rep)
    finally:
        lint_bot.SKILLS_DIR = old_skills_dir

    if ok and not rep.errors:
        catalog.refresh_index(skills_dir.parent.parent)
    py = python_cmd()
    names_str = ", ".join(p.name for p in adopted)
    print("\n下一步（上传技能到 Git）：")
    if rep.errors:
        print("  先按上方 ✗ 提示修正 workspace/skills/ 中的问题（如补全 SKILL.md frontmatter 或移除明文密钥）")
    elif saved and not args.saved:
        print(f"  可选（同步给本机保存的其他智能体）：{py} scripts/_ls().py --saved")
    print(f"  预览全部技能改动：{py} scripts/sync.py --push --scope skills -n")
    print(f'  确认后上传：{py} scripts/sync.py --push --scope skills -m "feat(skills): add {names_str}"')
    return 0 if ok else 1
