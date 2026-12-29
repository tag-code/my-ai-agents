#!/usr/bin/env python3
"""专家档案与通用技能体检（跨平台）。

用法：python scripts/lint_bot.py [ROLE ...] [--max-lines N] [--stale-days N]
  不带 ROLE 时检查 workspace/bots/ 下所有专家与 workspace/skills/ 下所有技能（跳过 _ 开头的目录，如 _template）
  默认值也可用环境变量 MAX_MEMORY_LINES（150）、STALE_DAYS（30）设置
退出码：有错误（✗）时为 1；只有警告（!）时为 0。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    BOTS_DIR, SKILLS_DIR, SYSTEM, SYSTEM_BOTS_PATH, SYSTEM_SKILLS_PATH, WORKSPACE, ConfigError, check_system,
    check_workspace, find_secrets, is_link, is_secret_line, read_text, secret_hint, setup_console,
)

ENTRY_RE = re.compile(r"^- \[(\d{4}-\d{2}-\d{2})\]\[[^\]]+\]\[(已验证|待验证)\] .+")
INCIDENT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+\.md$")
INCIDENT_REF_RE = re.compile(r"(?<![\w/.-])incidents/([A-Za-z0-9_.-]+\.md)")
PLACEHOLDER_RE = re.compile(r"\{\{[A-Z_]+\}\}")
TODO_MARK = "<!-- create-bot:"

# 疑似“项目信息”（应写到项目的 AGENTS.local.md，而不是专家记忆）。行内含 project-ok 放行。
PROJECT_OK_MARK = "project-ok"
_SRC_EXT = (r"java|kt|kts|groovy|scala|py|js|jsx|ts|tsx|vue|go|rs|rb|php|cs|c|cc|cpp|h|hpp|m|mm|swift|dart|"
            r"sql|xml|ya?ml|json|properties|gradle|sh|ps1|tf")
PROJECT_INFO_PATTERNS = [
    ("源码文件 + 行号", re.compile(
        rf"[\w.-]+\.(?:{_SRC_EXT})\b\s*(?:的\s*)?(?:第\s*\d+\s*行|:\d+\b|#L\d+|\(\s*line\s*\d+|\bline\s+\d+)",
        re.IGNORECASE)),
    ("绝对路径", re.compile(r"(?<![\w~])(?:/Users/|/home/|/root/|/data/|/opt/[\w.-]+/|[A-Za-z]:\\)")),
    ("提交号", re.compile(r"(?:commit|提交|revision|\brev\b|\bsha\b)[\s:：#=]*\b[0-9a-f]{7,40}\b", re.IGNORECASE)),
    ("内网地址", re.compile(
        r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")),
]


def safe_excerpt(line: str, excerpt: Optional[str] = None) -> str:
    """同一行可能触发多项诊断，截取或输出局部内容前先检查原行。"""
    if is_secret_line(line):
        return secret_hint(line)
    return line.strip() if excerpt is None else excerpt


def find_project_info(text: str) -> List[str]:
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        if PROJECT_OK_MARK in line:
            continue
        kinds = [name for name, rx in PROJECT_INFO_PATTERNS if rx.search(line)]
        if kinds:
            hits.append(f"{n}：[{'、'.join(kinds)}] {safe_excerpt(line)[:120]}")
    return hits


class Report:
    def __init__(self) -> None:
        self.errors = 0
        self.warnings = 0

    def err(self, msg: str) -> None:
        print(f"  ✗ {msg}")
        self.errors += 1

    def warn(self, msg: str) -> None:
        print(f"  ! {msg}")
        self.warnings += 1


def bot_files(d: Path) -> List[Path]:
    out: List[Path] = []
    for p in sorted(d.rglob("*")):
        if not p.is_file():
            continue
        parts = p.relative_to(d).parts
        if ".git" in parts or "__pycache__" in parts or p.suffix == ".pyc":
            continue
        out.append(p)
    return out


def rel(p: Path) -> str:
    for root in (BOTS_DIR.parent.parent, SKILLS_DIR.parent.parent):
        try:
            return p.relative_to(root).as_posix()
        except ValueError:
            pass
    return p.as_posix()


def lint_role(role: str, rep: Report, max_lines: int, cutoff: date, stale_days: int,
              *, bots_dir: Optional[Path] = None, label_prefix: str = "") -> None:
    active_bots = bots_dir if bots_dir is not None else BOTS_DIR
    d = active_bots / role
    print(f"[{label_prefix}{role}]")
    if not d.is_dir():
        tier = SYSTEM if active_bots.parent.name == SYSTEM else WORKSPACE
        rep.err(f"目录 {tier}/bots/{role} 不存在")
        return
    before = rep.errors + rep.warnings

    # 1. 必需文件
    for name in ("SOUL.md", "MEMORY.md"):
        if not (d / name).is_file():
            rep.err(f"缺少 {name}")
    if not (d / "incidents").is_dir():
        rep.err("缺少 incidents/ 目录")

    files = bot_files(d)
    contents = {f: read_text(f) for f in files}

    # 2. 未替换的占位符 / 待补全标记
    ph, todo = [], []
    for f, text in contents.items():
        for i, line in enumerate(text.splitlines(), 1):
            if PLACEHOLDER_RE.search(line):
                ph.append(f"{rel(f)}:{i}:{safe_excerpt(line)}")
            if TODO_MARK in line:
                todo.append(f"{rel(f)}:{i}:{safe_excerpt(line)}")
    if ph:
        rep.err("存在未替换的占位符：\n" + "\n".join(f"      {x}" for x in ph))
    if todo:
        rep.warn("还有待补全的 create-bot 标记：\n" + "\n".join(f"      {x}" for x in todo))

    # 3. MEMORY.md 行数、条目格式、过期待验证、incidents 引用断链
    mem = d / "MEMORY.md"
    referenced_incidents: Set[str] = set()
    if mem.is_file():
        lines = contents[mem].splitlines()
        if len(lines) > max_lines:
            rep.warn(f"MEMORY.md 共 {len(lines)} 行，超过 {max_lines} 行，建议瘦身")
        for n, line in enumerate(lines, 1):
            if not line.lstrip().startswith(">"):
                for m_ref in INCIDENT_REF_RE.finditer(line):
                    fname = m_ref.group(1)
                    referenced_incidents.add(fname)
                    if fname != "_TEMPLATE.md" and not (d / "incidents" / fname).is_file():
                        ref = safe_excerpt(line, m_ref.group(0))
                        rep.err(f"MEMORY.md:{n} 引用的详情文件不存在：{ref}")
            if not line.startswith("- ["):
                continue
            m = ENTRY_RE.match(line)
            if not m:
                rep.err(f"MEMORY.md:{n} 条目格式不规范：{safe_excerpt(line)[:80]}")
                continue
            try:
                entry_date = date.fromisoformat(m.group(1))
            except ValueError:
                rep.err(f"MEMORY.md:{n} 日期不合法：{safe_excerpt(line)[:80]}")
                continue
            if m.group(2) == "待验证" and entry_date < cutoff:
                rep.warn(f"MEMORY.md:{n} 待验证条目已超过 {stale_days} 天（{entry_date}），请复核")

    # 4. incidents 文件命名与孤立记录检查
    inc = d / "incidents"
    if inc.is_dir():
        for f in sorted(inc.glob("*.md")):
            if f.name == "_TEMPLATE.md":
                continue
            if not INCIDENT_RE.match(f.name):
                rep.warn(f"incidents/{f.name} 命名不符合 YYYY-MM-DD-<slug>.md")
            if mem.is_file() and f.name not in referenced_incidents:
                rep.warn(f"incidents/{f.name} 未在 MEMORY.md 中建立索引")

    # 5. 疑似密钥
    hits = []
    for f, text in contents.items():
        for n, line in find_secrets(text.splitlines()):
            hits.append(f"{rel(f)}:{n}:{secret_hint(line)}")
    if hits:
        rep.err("疑似写入了密钥：\n" + "\n".join(f"      {x}" for x in hits))

    # 6. 疑似项目信息（只检查记忆文件：MEMORY.md 与 incidents/，跳过模板）
    proj = []
    for f, text in contents.items():
        relp = f.relative_to(d).as_posix()
        if relp == "MEMORY.md" or (relp.startswith("incidents/") and f.name != "_TEMPLATE.md"):
            proj.extend(f"{rel(f)}:{h}" for h in find_project_info(text))
    if proj:
        rep.warn("疑似项目信息（应写到项目根目录的 AGENTS.local.md，或抽象成通用知识；确属通用可在行尾加 project-ok）：\n"
                 + "\n".join(f"      {x}" for x in proj))

    if rep.errors + rep.warnings == before:
        print("  ✓ 通过")


def parse_frontmatter(text: str) -> Optional[Dict[str, str]]:
    """解析 SKILL.md 顶部的简易 YAML frontmatter（支持单行值及多行缩进折叠值）。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None
    meta: Dict[str, str] = {}
    cur_key: Optional[str] = None
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if not raw[:1].isspace() and ":" in raw:
            k, v = raw.split(":", 1)
            cur_key = k.strip()
            val = v.strip().strip("\"'")
            meta[cur_key] = "" if val in ("|", ">", "|-", ">-") else val
        elif cur_key and raw[:1].isspace():
            meta[cur_key] = (meta[cur_key] + " " + raw.strip()).strip()
    return meta


def lint_skill(skill_dir: Path, rep: Report, *, label_prefix: str = "skill:") -> None:
    name = skill_dir.name
    print(f"[{label_prefix}{name}]")
    before = rep.errors + rep.warnings
    if os.path.lexists(str(skill_dir / ".git")):
        rep.err(
            "包含嵌套的 .git 目录/文件，Git 会将其视为空子模块而漏传文件"
            "（请删除该技能内的 .git，或用 link_skills.py --adopt 重新收编）"
        )
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        rep.err("缺少 SKILL.md")
        return

    files = bot_files(skill_dir)
    contents = {f: read_text(f) for f in files}
    meta = parse_frontmatter(contents[skill_md])
    if meta is None:
        rep.err("SKILL.md 缺少合法的 YAML frontmatter（--- ... ---）")
    else:
        if not meta.get("name"):
            rep.err("SKILL.md frontmatter 缺少非空 name 字段")
        elif meta["name"] != name:
            rep.warn(f"SKILL.md frontmatter 的 name 与目录名（{name}）不一致")
        if not meta.get("description"):
            rep.err("SKILL.md frontmatter 缺少非空 description 字段")

    ph, hits = [], []
    for f, text in contents.items():
        for i, line in enumerate(text.splitlines(), 1):
            if PLACEHOLDER_RE.search(line):
                ph.append(f"{rel(f)}:{i}:{safe_excerpt(line)}")
        for n, line in find_secrets(text.splitlines()):
            hits.append(f"{rel(f)}:{n}:{secret_hint(line)}")
    if ph:
        rep.err("存在未替换的占位符：\n" + "\n".join(f"      {x}" for x in ph))
    if hits:
        rep.err("疑似写入了密钥：\n" + "\n".join(f"      {x}" for x in hits))

    if rep.errors + rep.warnings == before:
        print("  ✓ 通过")


def main(argv: Optional[Sequence[str]] = None, *, scope: Sequence[str] = ("bots", "skills"),
         include_system: bool = True) -> int:
    setup_console()
    ap = argparse.ArgumentParser(description="专家档案与通用技能体检")
    ap.add_argument("roles", nargs="*", help="要检查的专家 ID，默认检查全部专家与技能")
    ap.add_argument("--max-lines", type=int, default=int(os.environ.get("MAX_MEMORY_LINES", 150)))
    ap.add_argument("--stale-days", type=int, default=int(os.environ.get("STALE_DAYS", 30)))
    args = ap.parse_args(argv)

    root = BOTS_DIR.parent.parent
    sys_bots = root / SYSTEM_BOTS_PATH
    sys_skills = root / SYSTEM_SKILLS_PATH
    try:
        if include_system and not args.roles:
            check_system(root)
            for name, path in (("bots", sys_bots), ("skills", sys_skills)):
                if name in scope and is_link(path):
                    raise ConfigError(f"system/{name}/ 不能是链接。")
        check_workspace(root)
        for name, path in (("bots", BOTS_DIR), ("skills", SKILLS_DIR)):
            if name in scope and is_link(path):
                raise ConfigError(f"workspace/{name}/ 不能是链接。")
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1

    sys_roles: List[str] = []
    if include_system and not args.roles and "bots" in scope and sys_bots.is_dir():
        sys_roles = [p.name for p in sorted(sys_bots.iterdir()) if p.is_dir() and not p.name.startswith("_")]

    roles = args.roles or (
        [p.name for p in sorted(BOTS_DIR.iterdir()) if p.is_dir() and not p.name.startswith("_")]
        if "bots" in scope and BOTS_DIR.is_dir() else []
    )

    sys_skill_dirs: List[Path] = []
    if include_system and not args.roles and "skills" in scope and sys_skills.is_dir():
        sys_skill_dirs = [p for p in sorted(sys_skills.iterdir()) if p.is_dir() and not p.name.startswith("_")]

    skill_dirs = (
        [p for p in sorted(SKILLS_DIR.iterdir()) if p.is_dir() and not p.name.startswith("_")]
        if "skills" in scope and not args.roles and SKILLS_DIR.is_dir() else []
    )
    if not sys_roles and not roles and not sys_skill_dirs and not skill_dirs:
        print("所选范围内没有需要体检的专家或技能")
        return 0

    rep = Report()
    cutoff = date.today() - timedelta(days=args.stale_days)
    for role in sys_roles:
        lint_role(role, rep, args.max_lines, cutoff, args.stale_days, bots_dir=sys_bots, label_prefix="system:")
    for role in roles:
        lint_role(role, rep, args.max_lines, cutoff, args.stale_days)
    for sdir in sys_skill_dirs:
        lint_skill(sdir, rep, label_prefix="system-skill:")
    for sdir in skill_dirs:
        lint_skill(sdir, rep)

    print()
    print(f"体检完成：{rep.errors} 个错误，{rep.warnings} 个警告")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
