"""my-ai-agents 脚本共用模块（只用标准库，Python 3.8+，兼容 Windows / macOS / Linux）。"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_DIR = Path(__file__).resolve().parent.parent
# Git 和 Markdown 使用仓库相对路径，实际访问文件时再加上对应的仓库根目录。
WORKSPACE = "workspace"
BOTS_PATH = WORKSPACE + "/bots"
SKILLS_PATH = WORKSPACE + "/skills"
AGENTS_PATH = WORKSPACE + "/agents.json"
PROFILE_ROOT = WORKSPACE + "/profile"
PROJECTS_ROOT = WORKSPACE + "/projects"
BOTS_DIR = REPO_DIR / BOTS_PATH
SKILLS_DIR = REPO_DIR / SKILLS_PATH
AGENTS_FILE = REPO_DIR / AGENTS_PATH
LOCAL_FILE = REPO_DIR / "local.json"
IS_WINDOWS = os.name == "nt"

# ---- 密钥检测正则（钩子与体检共用）----
SECRET_STRICT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{36,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|sk-[A-Za-z0-9_-]{20,}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
)
SECRET_KV = re.compile(
    r"""(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)["']?\s*[:=]\s*(["']?)([^\s"'`<>{}$]{8,})""",
    re.IGNORECASE,
)
SECRET_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
SECRET_MASK_RE = re.compile(r"^[*xX.]{8,}$")
ALLOW_MARK = "gitleaks:allow"
# 本身包含模式字符串的文件，扫描时跳过（相对仓库根目录的 POSIX 路径前缀）
SCAN_EXCLUDE = ("scripts/_common.py", ".githooks/")


def setup_console() -> None:
    """保证中文输出在 Windows 控制台不乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def die(msg: str, code: int = 1) -> None:
    print(f"错误：{msg}", file=sys.stderr)
    sys.exit(code)


def read_text(path: Path) -> str:
    """按 UTF-8 读取并保留原换行符（CRLF / LF）。"""
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        return fh.read()


def write_text(path: Path, text: str) -> None:
    """按 UTF-8 写入且不转换换行符。"""
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def _is_kv_placeholder(quote: str, raw_val: str) -> bool:
    """过滤非密钥占位写法：纯脱敏掩码（********），以及未加引号的大写环境变量名（如 DB_PASSWORD）。"""
    val = re.split(r"[，。；：、（]", raw_val, maxsplit=1)[0].rstrip(".,;:)]")
    if len(val) < 8 or SECRET_MASK_RE.match(val):
        return True
    if not quote and SECRET_ENV_NAME_RE.match(val):
        return True
    return False


def is_secret_line(line: str) -> bool:
    """判断单行是否包含疑似密钥；带 gitleaks:allow 的行放行。"""
    if ALLOW_MARK in line:
        return False
    if SECRET_STRICT.search(line):
        return True
    for m in SECRET_KV.finditer(line):
        if not _is_kv_placeholder(m.group(2), m.group(3)):
            return True
    return False


def find_secrets(lines: Sequence[str]) -> List[Tuple[int, str]]:
    """返回疑似密钥的 (行号, 行内容)，行号从 1 开始；带 gitleaks:allow 的行放行。"""
    return [(i, line.rstrip("\r\n")) for i, line in enumerate(lines, 1) if is_secret_line(line)]


def secret_hint(line: str) -> str:
    """仅描述已命中的规则，不输出原文或匹配值。"""
    kind = "凭据格式" if SECRET_STRICT.search(line) else "敏感字段赋值"
    return f"{kind}（原文已隐藏）"


def is_scan_excluded(rel_posix: str) -> bool:
    return any(rel_posix == p or rel_posix.startswith(p) for p in SCAN_EXCLUDE)


def git(*args: str, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    """在仓库根目录执行 git；中文路径原样输出。"""
    cmd = ["git", "-c", "core.quotepath=off", *args]
    return subprocess.run(
        cmd,
        cwd=str(REPO_DIR),
        check=check,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        encoding="utf-8",
        errors="replace",
    )


def python_cmd() -> str:
    """文档中提示用的 Python 命令名。"""
    return "python" if IS_WINDOWS else "python3"


# =====================================================================
# 路径解析
# =====================================================================
DIR_SPLIT_RE = re.compile(r"[,，;；\r\n]+")


def expand_path(raw: str) -> Path:
    """支持 ~ 与全角 ～，去掉首尾空格和引号。"""
    s = raw.strip().strip("\"'“”‘’").strip()
    s = s.replace("～", "~")
    return Path(os.path.expandvars(os.path.expanduser(s)))


def home_link_path() -> Path:
    """统一入口路径（环境变量 MY_AI_AGENTS_HOME 优先，默认 ~/my-ai-agents）。"""
    raw = os.environ.get("MY_AI_AGENTS_HOME")
    return expand_path(raw) if raw and raw.strip() else (Path.home() / "my-ai-agents")


def split_dirs(values: Sequence[str]) -> List[str]:
    """把多个 --dir 值按 , ， ; ； 换行 拆开（不按冒号拆，避免与 Windows 盘符冲突），去空、去重。"""
    out: List[str] = []
    seen = set()
    for v in values:
        for part in DIR_SPLIT_RE.split(v or ""):
            part = part.strip().strip("\"'“”‘’").strip().replace("～", "~")
            if not part:
                continue
            key = path_key(expand_path(part))
            if key not in seen:
                seen.add(key)
                out.append(part)
    return out


def path_key(p: Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def same_path(a: Path, b: Path) -> bool:
    try:
        return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))
    except OSError:
        return False


# =====================================================================
# 智能体注册表与本机配置
# =====================================================================
class ConfigError(Exception):
    pass


def check_workspace(root: Path) -> None:
    """工作区存在时，仅允许普通目录。"""
    folder = root / WORKSPACE
    if is_link(folder) or (folder.exists() and not folder.is_dir()):
        raise ConfigError(f"{WORKSPACE}/ 必须是仓库内的普通目录，不能是链接或文件。")


ALLOWED_AGENT_KEYS = {"label", "skills_dir", "detect"}


def _opt_str(name: str, info: Dict[str, Any], key: str) -> Optional[str]:
    val = info.get(key)
    if val is None:
        return None
    if not isinstance(val, str) or not val.strip():
        raise ConfigError(f'{AGENTS_FILE.name}：智能体 "{name}" 的 {key} 必须是非空字符串或 null')
    return val.strip()


def load_agents() -> Dict[str, Dict[str, Any]]:
    """读取 workspace/agents.json。格式错误时抛出 ConfigError。"""
    check_workspace(AGENTS_FILE.parent.parent)
    if is_link(AGENTS_FILE) or (AGENTS_FILE.exists() and not AGENTS_FILE.is_file()):
        raise ConfigError(f"{AGENTS_PATH} 必须是普通文件，不能是链接或目录。")
    try:
        data = json.loads(read_text(AGENTS_FILE))
    except FileNotFoundError:
        raise ConfigError(f"缺少 {AGENTS_PATH}")
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{AGENTS_FILE.name} 不是合法 JSON：第 {exc.lineno} 行第 {exc.colno} 列，{exc.msg}")
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, dict) or not agents:
        raise ConfigError(f"{AGENTS_FILE.name} 中缺少非空的 \"agents\" 对象")
    result: Dict[str, Dict[str, Any]] = {}
    for name, info in agents.items():
        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise ConfigError(f"{AGENTS_FILE.name}：智能体名称 \"{name}\" 只能包含小写字母、数字、- 和 _，且以字母开头")
        if not isinstance(info, dict):
            raise ConfigError(f"{AGENTS_FILE.name}：智能体 \"{name}\" 的配置必须是对象")
        unknown = set(info) - ALLOWED_AGENT_KEYS
        if unknown:
            raise ConfigError(
                f'{AGENTS_FILE.name}：智能体 "{name}" 含有未知字段：{", ".join(sorted(unknown))}'
                f'（可用：{", ".join(sorted(ALLOWED_AGENT_KEYS))}）'
            )
        label = _opt_str(name, info, "label") or name
        skills_dir = _opt_str(name, info, "skills_dir")
        detect = _opt_str(name, info, "detect")
        if detect is None and skills_dir is not None:
            detect = str(Path(skills_dir).parent)

        result[name] = {
            "label": label,
            "skills_dir": skills_dir,
            "detect": detect,
        }
    return result


def skill_agents(registry: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """筛出配置了 skills_dir、可参与技能目录链接的智能体。"""
    return {n: info for n, info in registry.items() if info.get("skills_dir")}


def agent_installed(info: Dict[str, Any]) -> bool:
    detect = info.get("detect")
    return bool(detect) and expand_path(detect).exists()


def load_local() -> Dict:
    """读取本机配置 local.json（不提交到 Git）。不存在时返回空字典；格式错误抛出 ConfigError。"""
    if not LOCAL_FILE.exists():
        return {}
    try:
        data = json.loads(read_text(LOCAL_FILE))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{LOCAL_FILE.name} 不是合法 JSON：第 {exc.lineno} 行，{exc.msg}")
    if not isinstance(data, dict):
        raise ConfigError(f"{LOCAL_FILE.name} 顶层必须是对象")
    return data


def save_local(data: Dict) -> None:
    write_text(LOCAL_FILE, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def list_skills() -> List[Path]:
    """仓库中可链接的技能目录（排除 _ 开头和没有 SKILL.md 的目录）。"""
    check_workspace(SKILLS_DIR.parent.parent)
    if is_link(SKILLS_DIR):
        raise ConfigError("workspace/skills/ 不能是链接。")
    if not SKILLS_DIR.is_dir():
        return []
    return sorted(
        p for p in SKILLS_DIR.iterdir()
        if p.is_dir() and not p.name.startswith("_") and (p / "SKILL.md").is_file()
    )


# =====================================================================
# 目录链接（软链接，Windows 失败时改用 Junction）
# =====================================================================
def is_link(p: Path) -> bool:
    """软链接或 Windows 目录联接。"""
    s = str(p)
    if os.path.islink(s):
        return True
    isjunction = getattr(os.path, "isjunction", None)  # Python 3.12+
    if isjunction and isjunction(s):
        return True
    if IS_WINDOWS and os.path.lexists(s):
        try:
            os.readlink(s)  # Python 3.8+ 在 Windows 上可读取 Junction
            return True
        except (OSError, ValueError):
            return False
    return False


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


def link_status(src: Path, dst: Path) -> str:
    """linked / missing / broken / occupied。"""
    s = str(dst)
    if not os.path.lexists(s):
        return "missing"
    if not os.path.exists(s):
        return "broken"
    return "linked" if same_path(dst, src) else "occupied"


def link_dir(src: Path, dst: Path) -> str:
    """创建目录链接。返回：exists-same / exists-other / symlink / junction / failed。"""
    if os.path.lexists(str(dst)):
        return "exists-same" if same_path(dst, src) else "exists-other"
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(str(src), str(dst), target_is_directory=True)
        return "symlink"
    except (OSError, NotImplementedError):
        pass
    if IS_WINDOWS:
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
    if not is_link(p):
        raise OSError(f"{p} 不是链接，拒绝删除")
    try:
        os.unlink(str(p))
    except OSError:
        os.rmdir(str(p))  # Windows 目录软链接 / Junction


def manual_hint(src: Path, dst: Path) -> str:
    if IS_WINDOWS:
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


def stale_links(target_dir: Path, skill_names: Sequence[str]) -> List[Path]:
    """target_dir 下指向本仓库 workspace/skills/、但对应技能已不存在的链接。"""
    if not target_dir.is_dir():
        return []
    out = []
    for child in sorted(target_dir.iterdir()):
        if child.name in skill_names:
            continue
        if is_link(child) and not child.exists() and points_into(child, SKILLS_DIR):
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
    if is_link(src):
        target = os.readlink(str(src))
        if target.startswith("\\\\?\\"):
            target = target[4:]
        status = link_dir(Path(target), dst) if IS_WINDOWS else None
        if not IS_WINDOWS:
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
    key = path_key(original)
    for b in get_backups(local):
        if path_key(Path(b["original"])) == key:
            return b
    return None


def add_backup(local: Dict, original: Path, backup: Path) -> None:
    items = [b for b in get_backups(local) if path_key(Path(b["original"])) != path_key(original)]
    items.append({"original": str(original), "backup": str(backup), "time": time.strftime("%Y-%m-%d %H:%M:%S")})
    local["link_backups"] = items


def remove_backup(local: Dict, original: Path) -> None:
    key = path_key(original)
    local["link_backups"] = [b for b in get_backups(local) if path_key(Path(b["original"])) != key]
    if not local["link_backups"]:
        local.pop("link_backups", None)
