#!/usr/bin/env python3
"""提交前密钥扫描（跨平台）。

用法：
  python scripts/scan_secrets.py --staged        扫描 git 暂存区新增的行（pre-commit 钩子调用）
  python scripts/scan_secrets.py PATH [PATH...]  扫描指定文件或目录
选项：
  --no-gitleaks  即使安装了 gitleaks 也使用内置正则

装了 gitleaks 时优先用 gitleaks；误报的行可加注释标记 gitleaks:allow 放行。
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    REPO_DIR, find_secrets, git, is_scan_excluded, is_secret_line, read_text, secret_hint, setup_console,
)

HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def run_gitleaks_staged() -> int:
    exe = shutil.which("gitleaks")
    assert exe
    probe = subprocess.run([exe, "git", "--help"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if probe.returncode == 0:
        cmd = [exe, "git", "--pre-commit", "--staged", "--redact", "--no-banner"]
    else:
        cmd = [exe, "protect", "--staged", "--redact", "--no-banner"]
    return subprocess.run(cmd, cwd=str(REPO_DIR)).returncode


def run_gitleaks_paths(paths: List[str]) -> Optional[int]:
    """用 gitleaks 扫描指定文件或目录；当前版本不支持对应子命令时返回 None 回退内置正则。"""
    exe = shutil.which("gitleaks")
    assert exe
    if subprocess.run([exe, "dir", "--help"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        base_cmd = [exe, "dir", "--redact", "--no-banner"]
        use_source = False
    elif subprocess.run([exe, "detect", "--help"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        base_cmd = [exe, "detect", "--no-git", "--redact", "--no-banner"]
        use_source = True
    else:
        return None
    rc = 0
    for p in paths:
        cmd = [*base_cmd, "--source", p] if use_source else [*base_cmd, p]
        code = subprocess.run(cmd, cwd=str(REPO_DIR)).returncode
        if code != 0:
            rc = code
    return rc


def scan_diff_text(diff: str) -> List[Tuple[int, str]]:
    """从 git diff -U0 文本中扫描新增行，返回 (新文件真实行号, 行内容)。"""
    hits: List[Tuple[int, str]] = []
    lineno = 0
    for raw in diff.splitlines():
        if raw.startswith("@@"):
            m = HUNK_RE.match(raw)
            if m:
                lineno = int(m.group(1))
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            line = raw[1:]
            if is_secret_line(line):
                hits.append((lineno, line.rstrip("\r\n")))
            lineno += 1
        elif not raw.startswith("-") and not raw.startswith("\\"):
            if lineno:
                lineno += 1
    return hits


def scan_staged() -> List[Tuple[str, List[Tuple[int, str]]]]:
    names = git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACM").stdout
    results = []
    for name in filter(None, names.split("\0")):
        if is_scan_excluded(name):
            continue
        diff = git("diff", "--cached", "-U0", "--no-color", "--", name).stdout
        hits = scan_diff_text(diff)
        if hits:
            results.append((name, hits))
    return results


def scan_paths(paths: List[str]) -> List[Tuple[str, List[Tuple[int, str]]]]:
    results = []
    for p in paths:
        root = Path(p)
        files = [root] if root.is_file() else sorted(f for f in root.rglob("*") if f.is_file())
        for f in files:
            try:
                rel = f.resolve().relative_to(REPO_DIR).as_posix()
            except ValueError:
                rel = f.as_posix()
            if is_scan_excluded(rel) or "/.git/" in f"/{rel}" or "/__pycache__/" in f"/{rel}" or f.suffix == ".pyc":
                continue
            hits = find_secrets(read_text(f).splitlines())
            if hits:
                results.append((rel, hits))
    return results


def main(argv: Optional[Sequence[str]] = None) -> int:
    setup_console()
    ap = argparse.ArgumentParser(description="提交前密钥扫描")
    ap.add_argument("--staged", action="store_true", help="扫描 git 暂存区新增的行")
    ap.add_argument("--no-gitleaks", action="store_true", help="不使用 gitleaks")
    ap.add_argument("paths", nargs="*")
    args = ap.parse_args(argv)

    if not args.staged and not args.paths:
        ap.print_help()
        return 2
    if args.staged and args.paths:
        ap.error("--staged 不能与 PATH 同时使用")

    if not args.no_gitleaks and shutil.which("gitleaks"):
        if args.staged:
            return run_gitleaks_staged()
        gl_code = run_gitleaks_paths(args.paths)
        if gl_code is not None:
            return gl_code

    results = scan_staged() if args.staged else scan_paths(args.paths)
    if not results:
        return 0

    for name, hits in results:
        print(f"⚠️  疑似密钥：{name}")
        for n, line in hits:
            print(f"    {n}: {secret_hint(line)}")
    print()
    print("提交已阻止：请改为只记录变量名/别名。确属误报可在该行加 gitleaks:allow。")
    if not shutil.which("gitleaks"):
        print("（建议安装 gitleaks 获得更完整的检测：https://github.com/gitleaks/gitleaks#installing）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
