"""跨平台目录链接（软链接 / Windows Junction）与同名冲突备份还原状态机。"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import _common


def link_target(p: Path) -> Optional[str]:
    try:
        target = os.readlink(str(p))
    except (OSError, ValueError):
        return None
    if target.startswith("\\\\?\\"):
        target = target[4:]
    if not os.path.isabs(target):
        target = os.path.join(os.path.dirname(str(p)), target)
    return os.path.normcase(os.path.abspath(target))


def points_into(p: Path, root: Path) -> bool:
    """链接 p 的目标是否位于 root 之内（目标已删除的断链也能判断）。"""
    target = link_target(p)
    if target is None:
        return False
    targets = {target, os.path.normcase(os.path.realpath(target))}  # 解析路径中的软链接部分（如 /var -> /private/var）
    roots = {os.path.normcase(os.path.abspath(str(root))), os.path.normcase(os.path.realpath(str(root)))}
    return any(t == r or t.startswith(r + os.sep) for t in targets for r in roots)


def points_into_any(p: Path, roots: Sequence[Path]) -> bool:
    return any(points_into(p, r) for r in roots)


def link_status(src: Path, dst: Path) -> str:
    """linked / missing / broken / occupied。"""
    s = str(dst)
    if not os.path.lexists(s):
        return "missing"
    if not os.path.exists(s):
        return "broken"
    return "linked" if _common.same_path(dst, src) else "occupied"


def link_dir(src: Path, dst: Path) -> str:
    """创建目录链接。返回：exists-same / exists-other / symlink / junction / failed。"""
    if os.path.lexists(str(dst)):
        return "exists-same" if _common.same_path(dst, src) else "exists-other"
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(str(src), str(dst), target_is_directory=True)
        return "symlink"
    except (OSError, NotImplementedError):
        pass
    if _common.IS_WINDOWS:
        res = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(dst), str(src)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode == 0:
            return "junction"
    return "failed"


def remove_link(p: Path) -> None:
    """只删除链接本身（软链接或 Junction），不会删除真实目录。"""
    if not _common.is_link(p):
        raise OSError(f"{p} 不是链接，拒绝删除")
    try:
        os.unlink(str(p))
    except OSError:
        os.rmdir(str(p))  # Windows 目录软链接 / Junction


def manual_hint(src: Path, dst: Path) -> str:
    if _common.IS_WINDOWS:
        return f'请在“开发者模式”下重试，或手动执行：mklink /J "{dst}" "{src}"'
    return f'请手动执行：ln -s "{src}" "{dst}"'


def report_link(status: str, src: Path, dst: Path, label: str) -> bool:
    if status == "exists-same":
        print(f"✓ {dst} 已指向{label}")
    elif status == "exists-other":
        print(f"  跳过 {dst}（已存在且不是{label}）")
    elif status == "symlink":
        print(f"✓ 已创建软链接 {dst} -> {src}")
    elif status == "junction":
        print(f"✓ 已创建目录联接（Junction）{dst} -> {src}")
    else:
        print(f"✗ 无法创建链接 {dst}。{manual_hint(src, dst)}")
        return False
    return True


def stale_links(target_dir: Path, skill_names: Sequence[str],
                roots: Optional[Sequence[Path]] = None) -> List[Path]:
    """target_dir 下指向本仓库技能目录（system/skills 或 workspace/skills）、但对应技能已不存在的链接。"""
    if not target_dir.is_dir():
        return []
    active_roots = tuple(roots) if roots is not None else _common.skill_roots()
    out = []
    for child in sorted(target_dir.iterdir()):
        if child.name in skill_names:
            continue
        if _common.is_link(child) and not child.exists() and points_into_any(child, active_roots):
            out.append(child)
    return out


# =====================================================================
# 同名冲突备份 / 还原（备份放在技能目录外的同级目录，避免被智能体当成技能加载）
# =====================================================================
def backup_dir_for(target_dir: Path) -> Path:
    """~/.codex/skills -> ~/.codex/__skills.bak"""
    return target_dir.parent / f"__{target_dir.name}.bak"


def _unique_backup_path(bdir: Path, name: str) -> Path:
    dest = bdir / name
    if not os.path.lexists(str(dest)):
        return dest
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = bdir / f"{name}.{stamp}"
    i = 1
    while os.path.lexists(str(dest)):
        dest = bdir / f"{name}.{stamp}-{i}"
        i += 1
    return dest


def _move_entry(src: Path, dst: Path) -> None:
    """移动目录或链接本身（链接只移动链接，不碰指向的内容）。跨磁盘时：目录用 shutil.move，链接重建。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(str(src), str(dst))
        return
    except OSError:
        pass
    if _common.is_link(src):
        target = os.readlink(str(src))
        if target.startswith("\\\\?\\"):
            target = target[4:]
        status = link_dir(Path(target), dst) if _common.IS_WINDOWS else None
        if not _common.IS_WINDOWS:
            os.symlink(target, str(dst), target_is_directory=True)
        elif status not in ("symlink", "junction"):
            raise OSError(f"无法在 {dst} 重建链接")
        remove_link(src)
    else:
        shutil.move(str(src), str(dst))


def backup_entry(dst: Path) -> Path:
    """把占用 dst 的目录/链接移到备份目录，返回备份路径。"""
    bdir = backup_dir_for(dst.parent)
    dest = _unique_backup_path(bdir, dst.name)
    _move_entry(dst, dest)
    return dest


def restore_entry(backup: Path, original: Path) -> str:
    """还原备份。返回 restored / occupied（原位置被占用）/ missing（备份已丢失）。"""
    if not os.path.lexists(str(backup)):
        return "missing"
    if os.path.lexists(str(original)):
        return "occupied"
    _move_entry(backup, original)
    try:
        bdir = backup.parent
        if bdir.is_dir() and not any(bdir.iterdir()):
            bdir.rmdir()
    except OSError:
        pass
    return "restored"


def get_backups(local: Dict) -> List[Dict[str, str]]:
    items = local.get("link_backups")
    return [b for b in items if isinstance(b, dict) and b.get("original") and b.get("backup")] if isinstance(items, list) else []


def find_backup(local: Dict, original: Path) -> Optional[Dict[str, str]]:
    key = _common.path_key(original)
    for b in get_backups(local):
        if _common.path_key(Path(b["original"])) == key:
            return b
    return None


def add_backup(local: Dict, original: Path, backup: Path) -> None:
    items = [b for b in get_backups(local) if _common.path_key(Path(b["original"])) != _common.path_key(original)]
    items.append({"original": str(original), "backup": str(backup), "time": time.strftime("%Y-%m-%d %H:%M:%S")})
    local["link_backups"] = items


def remove_backup(local: Dict, original: Path) -> None:
    key = _common.path_key(original)
    local["link_backups"] = [b for b in get_backups(local) if _common.path_key(Path(b["original"])) != key]
    if not local["link_backups"]:
        local.pop("link_backups", None)
