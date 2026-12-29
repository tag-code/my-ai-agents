"""my-ai-agents 脚本共用模块（只用标准库，Python 3.8+，兼容 Windows / macOS / Linux）。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

_DEFAULT_REPO = Path(__file__).resolve().parent.parent
REPO_DIR = _DEFAULT_REPO
# Git 和 Markdown 使用仓库相对路径，实际访问文件时再加上对应的仓库根目录。
SYSTEM = "system"
SYSTEM_BOTS_PATH = SYSTEM + "/bots"
SYSTEM_SKILLS_PATH = SYSTEM + "/skills"
SYSTEM_AGENTS_PATH = SYSTEM + "/agents.json"
SYSTEM_PROFILE_PATH = SYSTEM + "/profile"
SYSTEM_PROJECTS_PATH = SYSTEM + "/projects"
SYSTEM_TODOS_PATH = SYSTEM + "/todos"
SYSTEM_TEMPLATES_PATH = SYSTEM + "/templates"

WORKSPACE = "workspace"
BOTS_PATH = WORKSPACE + "/bots"
SKILLS_PATH = WORKSPACE + "/skills"
AGENTS_PATH = WORKSPACE + "/agents.json"
PROFILE_ROOT = WORKSPACE + "/profile"
PROJECTS_ROOT = WORKSPACE + "/projects"
TODOS_ROOT = WORKSPACE + "/todos"

SYSTEM_DIR = REPO_DIR / SYSTEM
SYSTEM_BOTS_DIR = REPO_DIR / SYSTEM_BOTS_PATH
SYSTEM_SKILLS_DIR = REPO_DIR / SYSTEM_SKILLS_PATH
SYSTEM_AGENTS_FILE = REPO_DIR / SYSTEM_AGENTS_PATH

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


def check_system(root: Path) -> None:
    """系统目录存在时，仅允许普通目录。"""
    folder = root / SYSTEM
    if is_link(folder) or (folder.exists() and not folder.is_dir()):
        raise ConfigError(f"{SYSTEM}/ 必须是仓库内的普通目录，不能是链接或文件。")


def check_workspace(root: Path) -> None:
    """工作区存在时，仅允许普通目录。"""
    folder = root / WORKSPACE
    if is_link(folder) or (folder.exists() and not folder.is_dir()):
        raise ConfigError(f"{WORKSPACE}/ 必须是仓库内的普通目录，不能是链接或文件。")


ALLOWED_AGENT_KEYS = {"label", "skills_dir", "detect"}


def _opt_str(label: str, name: str, info: Dict[str, Any], key: str) -> Optional[str]:
    val = info.get(key)
    if val is None:
        return None
    if not isinstance(val, str) or not val.strip():
        raise ConfigError(f'{label}：智能体 "{name}" 的 {key} 必须是非空字符串或 null')
    return val.strip()


def _parse_agents_file(path: Path, rel_label: str, *, allow_empty: bool = False) -> Dict[str, Dict[str, Any]]:
    if is_link(path) or not path.is_file():
        raise ConfigError(f"{rel_label} 必须是普通文件，不能是链接或目录。")
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{rel_label} 不是合法 JSON：第 {exc.lineno} 行第 {exc.colno} 列，{exc.msg}")
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, dict) or (not agents and not allow_empty):
        raise ConfigError(f'{rel_label} 中缺少非空的 "agents" 对象')
    result: Dict[str, Dict[str, Any]] = {}
    for name, info in agents.items():
        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise ConfigError(f'{rel_label}：智能体名称 "{name}" 只能包含小写字母、数字、- 和 _，且以字母开头')
        if not isinstance(info, dict):
            raise ConfigError(f'{rel_label}：智能体 "{name}" 的配置必须是对象')
        unknown = set(info) - ALLOWED_AGENT_KEYS
        if unknown:
            raise ConfigError(
                f'{rel_label}：智能体 "{name}" 含有未知字段：{", ".join(sorted(unknown))}'
                f'（可用：{", ".join(sorted(ALLOWED_AGENT_KEYS))}）'
            )
        label = _opt_str(rel_label, name, info, "label") or name
        skills_dir = _opt_str(rel_label, name, info, "skills_dir")
        detect = _opt_str(rel_label, name, info, "detect")
        if detect is None and skills_dir is not None:
            detect = str(Path(skills_dir).parent)

        result[name] = {
            "label": label,
            "skills_dir": skills_dir,
            "detect": detect,
        }
    return result


def _resolve_agent_files() -> Tuple[Path, Path]:
    ws_file = AGENTS_FILE
    default_sys = _DEFAULT_REPO / SYSTEM_AGENTS_PATH
    if SYSTEM_AGENTS_FILE != default_sys:
        sys_file = SYSTEM_AGENTS_FILE
    elif ws_file.parent.name == WORKSPACE:
        sys_file = ws_file.parent.parent / SYSTEM_AGENTS_PATH
    else:
        sys_file = REPO_DIR / SYSTEM_AGENTS_PATH
    return sys_file, ws_file


def load_agents() -> Dict[str, Dict[str, Any]]:
    """先读取 system/agents.json，再按需叠加 workspace/agents.json（同名项用户级覆盖系统级）。"""
    sys_file, ws_file = _resolve_agent_files()
    if sys_file.parent.name == SYSTEM:
        check_system(sys_file.parent.parent)
    if ws_file.parent.name == WORKSPACE:
        check_workspace(ws_file.parent.parent)
    sys_exists = os.path.lexists(str(sys_file))
    ws_exists = os.path.lexists(str(ws_file))
    if not sys_exists and not ws_exists:
        raise ConfigError(f"缺少 {SYSTEM_AGENTS_PATH}")
    result: Dict[str, Dict[str, Any]] = {}
    if sys_exists:
        result.update(_parse_agents_file(sys_file, SYSTEM_AGENTS_PATH, allow_empty=False))
    if ws_exists:
        result.update(_parse_agents_file(ws_file, AGENTS_PATH, allow_empty=bool(result)))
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


def skill_roots(ws_skills: Optional[Path] = None) -> Tuple[Path, ...]:
    """返回生效的技能根目录元组：存在双层结构时为 (system/skills, workspace/skills)，隔离扁平目录时为单根。"""
    ws = ws_skills if ws_skills is not None else SKILLS_DIR
    default_sys = _DEFAULT_REPO / SYSTEM_SKILLS_PATH
    if SYSTEM_SKILLS_DIR != default_sys:
        return (SYSTEM_SKILLS_DIR, ws)
    if ws.parent.name == WORKSPACE:
        return (ws.parent.parent / SYSTEM_SKILLS_PATH, ws)
    return (ws,)


def _scan_skill_dir(folder: Path) -> List[Path]:
    if folder.parent.name == SYSTEM:
        check_system(folder.parent.parent)
    elif folder.parent.name == WORKSPACE:
        check_workspace(folder.parent.parent)
    if is_link(folder):
        raise ConfigError(f"{folder.parent.name}/{folder.name}/ 不能是链接。")
    if not folder.is_dir():
        return []
    return sorted(
        p for p in folder.iterdir()
        if p.is_dir() and not p.name.startswith("_") and not is_link(p) and (p / "SKILL.md").is_file()
    )


def list_skills(ws_skills: Optional[Path] = None) -> List[Path]:
    """可链接的技能目录：先列出内置 system/skills/，再列出用户 workspace/skills/（同名时 workspace 覆盖 system）。"""
    roots = skill_roots(ws_skills)
    if len(roots) == 2:
        sys_items = _scan_skill_dir(roots[0])
        usr_items = _scan_skill_dir(roots[1])
        usr_names = {p.name for p in usr_items}
        return [p for p in sys_items if p.name not in usr_names] + usr_items
    return _scan_skill_dir(roots[0])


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


# =====================================================================
# Markdown 条目扫描共用类型与工具
# =====================================================================
class Record(NamedTuple):
    section: str
    label: str
    terms: str


def regular(path: Path) -> bool:
    return not is_link(path) and path.is_file()


def bullets(path: Path, pattern: re.Pattern) -> Iterator[tuple]:
    """只识别真实条目，忽略模板、引用、代码示例和无效日期。"""
    if not regular(path):
        return
    fence = ""
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        for number, line in enumerate(stream, 1):
            block = re.match(r"^\s*(`{3,}|~{3,})", line)
            if block:
                delimiter = block.group(1)
                if not fence:
                    fence = delimiter
                elif delimiter.startswith(fence):
                    fence = ""
                continue
            match = pattern.match(line) if not fence else None
            if match:
                try:
                    date.fromisoformat(match[1])
                except ValueError:
                    continue
                yield number, match


from _fs_links import (  # noqa: E402, F401
    _move_entry, _unique_backup_path, add_backup, backup_dir_for, backup_entry, find_backup,
    get_backups, link_dir, link_status, link_target, manual_hint, points_into, points_into_any,
    remove_backup, remove_link, report_link, restore_entry, stale_links,
)
