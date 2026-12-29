#!/usr/bin/env python3
"""按方向和范围同步 workspace/ 下的档案。上传前备份并还原 scripts/、docs/、system/ 的已跟踪改动。

python scripts/sync.py --pull|--push|--both [--scope all|bots,skills|profile|projects|todos] [-n]
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.modules.setdefault("sync", sys.modules[__name__])
import _common  # noqa: E402
import catalog  # noqa: E402
from _common import (  # noqa: E402
    AGENTS_PATH, BOTS_PATH, REPO_DIR, SKILLS_PATH, WORKSPACE, git, setup_console,
)
import link_skills  # noqa: E402
from _sync_scope import (  # noqa: E402
    ARCHIVE_DIRS, Comparison, SyncError,
    apply_files, describe, existing_paths, names, overlay, require_scoped_history,
    resolve, upload_paths,
)
import lint_bot  # noqa: E402
import scan_secrets  # noqa: E402
from _sync_guard import (  # noqa: E402, F401
    ALL_PATHS, SYNC_PATHS, archive_roots, backup_protected, check_local_layout, checked_local_paths,
    checked_remote_paths, git_path, parse_scope, protect_archives, protect_upload, rebase_in_progress,
)


def run_archive_lint(paths: List[str]) -> int:
    checked_local_paths(paths)
    if not set(paths).intersection(SYNC_PATHS):
        return 0
    old_agents, old_sys_agents = _common.AGENTS_FILE, _common.SYSTEM_AGENTS_FILE
    old_bots, old_skills = lint_bot.BOTS_DIR, lint_bot.SKILLS_DIR
    try:
        _common.AGENTS_FILE = REPO_DIR / AGENTS_PATH
        _common.SYSTEM_AGENTS_FILE = REPO_DIR / _common.SYSTEM_AGENTS_PATH
        if AGENTS_PATH in paths and _common.AGENTS_FILE.is_file():
            try:
                _common.load_agents()
                print(f"[{AGENTS_PATH}]\n  ✓ 通过")
            except _common.ConfigError as exc:
                print(f"[{AGENTS_PATH}]\n  ✗ {exc}")
                return 1
        lint_bot.BOTS_DIR = REPO_DIR / BOTS_PATH
        lint_bot.SKILLS_DIR = REPO_DIR / SKILLS_PATH
        return lint_bot.main([], scope=[Path(p).name for p in ARCHIVE_DIRS if p in paths], include_system=False)
    finally:
        _common.AGENTS_FILE, _common.SYSTEM_AGENTS_FILE = old_agents, old_sys_agents
        lint_bot.BOTS_DIR, lint_bot.SKILLS_DIR = old_bots, old_skills


def preview_changes(existing: List[str]) -> str:
    """使用临时索引预览将要提交的文件，不修改真实的 .git/index。"""
    real_index = git_path("index")
    with tempfile.TemporaryDirectory(prefix="my-ai-agents-sync-") as tmp_dir:
        tmp_index = Path(tmp_dir) / "index"
        if real_index.is_file():
            shutil.copy2(str(real_index), str(tmp_index))
        env = {**os.environ, "GIT_INDEX_FILE": str(tmp_index)}
        addable = existing_paths(existing, include_deleted=False)
        if addable:
            subprocess.run(
                ["git", "-c", "core.quotepath=off", "add", "--", *addable],
                cwd=str(REPO_DIR), env=env, check=True,
            )
        res = subprocess.run(
            ["git", "-c", "core.quotepath=off", "diff", "--cached", "--name-status", "--", *existing],
            cwd=str(REPO_DIR), env=env, check=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
        )
        return res.stdout


class PushPlan(NamedTuple):
    # 无上游时按 origin 和当前分支预览。
    branch: Optional[str]
    ahead: Optional[int]  # 缺少本地远端跟踪引用时无法离线确定数量


def push_plan() -> Optional[PushPlan]:
    """只查询本地引用，离线预览待推送的提交数。"""
    branch = None
    ref = "@{u}"
    if git("rev-parse", "--verify", ref, check=False).returncode != 0:
        if git("remote", "get-url", "origin", check=False).returncode != 0:
            return None
        if git("rev-parse", "--verify", "HEAD", check=False).returncode != 0:
            return PushPlan(git("symbolic-ref", "--short", "HEAD").stdout.strip(), 0)
        branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        ref = f"refs/remotes/origin/{branch}"
        if git("rev-parse", "--verify", ref, check=False).returncode != 0:
            return PushPlan(branch, None)
    return PushPlan(branch, int(git("rev-list", "--count", f"{ref}..HEAD").stdout.strip()))


def commit_changes(paths: List[str], message: str) -> bool:
    paths = upload_paths(paths)
    selected = existing_paths(paths)
    if not selected or not preview_changes(selected):
        return False
    print("\n正在执行档案体检...")
    if run_archive_lint(paths) != 0:
        raise SyncError("提交已阻止：请先修复上面的 ✗ 体检错误后再同步。")
    addable = existing_paths(selected, include_deleted=False)
    if addable:
        git("add", "-A", "--", *addable, capture=False)
    print("将提交以下文件：")
    print(git("diff", "--cached", "--name-status", "--", *selected).stdout, end="")
    hooks = git("config", "--get", "core.hooksPath", check=False).stdout.strip()
    hook = REPO_DIR / ".githooks" / "pre-commit"
    if hooks != ".githooks" or not hook.is_file() or not os.access(str(hook), os.X_OK):
        if scan_secrets.main(["--staged"]) != 0:
            raise SyncError("提交已阻止：密钥扫描未通过。")
    git("commit", "-m", message, "--", *selected, capture=False)
    return True


def preview(mode: str, paths: List[str]) -> None:
    print("离线预览，仅依据本地跟踪记录，无法确认云端是否有新改动。")
    if mode != "pull":
        protect_upload(preview_only=True)
    plan = push_plan()
    tip = ""
    if plan:
        tip = resolve("@{u}" if plan.branch is None else f"refs/remotes/origin/{plan.branch}")
    branch = git("symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()
    paths = checked_remote_paths(checked_local_paths(paths, branch), tip)
    if tip and resolve("HEAD"):
        view = Comparison(branch, tip, paths, both=mode == "both")
        if mode in ("pull", "both"):
            describe("已知云端改动", view.base, view.remote, paths)
        if mode in ("push", "both"):
            describe("本地改动（含已提交）", view.base, view.local, upload_paths(paths))
        protect_archives(view, mode)
        if not view.download and not view.upload:
            print("所选范围暂无已知差异。")
    elif mode != "pull":
        selected = existing_paths(upload_paths(paths))
        diff = preview_changes(selected) if selected else ""
        if diff:
            print("将提交以下文件（预览模式，未暂存、未提交、未推送）：")
            print(diff, end="")
        else:
            print("没有需要提交的改动。")
    if mode != "pull" and tip and plan and plan.ahead:
        require_scoped_history(tip, paths)
    if plan is None:
        print("未配置上游或远端仓库 origin。")
    elif plan.ahead is None and mode == "pull":
        print("本地没有对应的远端跟踪记录，无法离线确定待下载的内容。")
    elif plan.ahead is None:
        print(f"本地分支 {plan.branch} 待推送到 origin（本地没有对应的远端跟踪记录，数量未知）。")
    elif plan.ahead:
        print(f"根据本地跟踪记录，已有 {plan.ahead} 个本地提交待推送。")


def fetch(branch: str, *, allow_missing: bool = False) -> Tuple[str, str, str]:
    # 从配置读取真实跟踪目标，支持本地分支和远端分支不同名。
    remote = git("config", "--get", f"branch.{branch}.remote", check=False).stdout.strip() or "origin"
    ref = git("config", "--get", f"branch.{branch}.merge", check=False).stdout.strip() or f"refs/heads/{branch}"
    if remote == "." or not ref.startswith("refs/heads/") or git("remote", "get-url", remote, check=False).returncode:
        raise SyncError("未配置可同步的远端仓库，请先配置分支上游或 origin。")
    if allow_missing and not resolve("@{u}"):
        probe = git("ls-remote", "--exit-code", "--heads", remote, ref, check=False)
        if probe.returncode == 2:
            return remote, ref, ""
        if probe.returncode:
            raise SyncError("无法确认云端分支状态，已停止上传。")
    git("fetch", "--no-tags", "--no-recurse-submodules", remote, ref, capture=False)
    return remote, ref, git("rev-parse", "--verify", "FETCH_HEAD").stdout.strip()


def check_push_target(remote: str, ref: str, tip: str) -> None:
    """若单独配置了推送地址，确保历史检查的基准也适用于实际推送目标。"""
    source = git("remote", "get-url", remote).stdout.strip()
    for target in git("remote", "get-url", "--push", "--all", remote).stdout.splitlines():
        if target == source:
            continue
        probe = git("ls-remote", "--refs", "--", target, ref, check=False)
        if probe.returncode or probe.stdout.partition("\t")[0] != tip:
            raise SyncError("推送目标和下载来源的分支版本不一致或无法核实，已停止上传。请核对远端配置。")


def publish_partial(view: Comparison, remote: str, ref: str, message: str) -> None:
    """若远端还包含范围外更新，在隔离工作树中仅提交选定的本地增量。"""
    global REPO_DIR
    root = REPO_DIR
    original = _common.REPO_DIR, scan_secrets.REPO_DIR
    with tempfile.TemporaryDirectory(prefix="agents-publish-") as tmp:
        work = Path(tmp) / "archive"
        # 不检出云端的钩子或脚本。只在临时工作树物化本次涉及的档案和本地版本的提交检查。
        git("worktree", "add", "--quiet", "--detach", "--no-checkout", str(work), view.remote)
        try:
            git("-C", str(work), "read-tree", view.remote)
            selected = git("ls-tree", "--name-only", view.remote, "--", *view.paths).stdout.splitlines()
            if selected:
                git("-C", str(work), "restore", "--worktree", "--source=" + view.remote, "--", *selected)
            trusted = git("ls-tree", "--name-only", view.head, "--", ".githooks", "scripts").stdout.splitlines()
            if trusted:
                git("-C", str(work), "restore", "--worktree", "--source=" + view.head, "--", *trusted)
            apply_files(view.base, view.local, view.upload, work)
            # 临时工作树不继承用户的暂存区，仅按已核对的增量登记文件，避免漏掉显式暂存的忽略项。
            git("-C", str(work), "--literal-pathspecs", "restore", "--staged",
                "--source=" + view.local, "--", *sorted(view.upload))
            try:
                REPO_DIR = _common.REPO_DIR = scan_secrets.REPO_DIR = work
                if not commit_changes(list(view.paths), message):
                    raise SyncError("未生成预期的局部提交，已停止上传。")
                tip = resolve("HEAD")
            finally:
                REPO_DIR = root
                _common.REPO_DIR, scan_secrets.REPO_DIR = original
            require_scoped_history(view.remote, view.paths, tip)
            git("push", remote, f"{tip}:{ref}", capture=False)
            git("update-ref", view.marker, overlay(view.partial or view.common, tip, view.paths))
            print("已上传所选改动。其他范围尚未更新，本地分支暂不前进，请继续用 sync.py 同步。")
        finally:
            git("worktree", "remove", "--force", str(work))


def sync_direction(args, paths: List[str]) -> int:
    branch = git("symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()
    if not branch or not resolve("HEAD"):
        raise SyncError("请在已有提交的本地分支上同步。")
    paths = checked_local_paths(paths, branch)
    remote, ref, tip = fetch(branch, allow_missing=args.mode == "push")
    paths = checked_remote_paths(paths, tip)
    if args.mode != "pull":
        check_push_target(remote, ref, tip)
        require_scoped_history(tip, paths)
    if not tip:
        # 新分支会公开从根提交开始的所有历史，不能只检查新暂存的文件。
        protect_upload()
        commit_changes(paths, args.message)
        require_scoped_history("", paths)
        git("push", "-u", remote, f"HEAD:{ref}", capture=False)
        print("已上传到云端并建立上游。")
        return 0
    view = Comparison(branch, tip, paths, both=args.mode == "both")
    if args.mode != "push":
        describe("云端改动", view.base, tip, paths)
    if args.mode != "pull":
        describe("本地改动", view.base, view.local, upload_paths(paths))
    protect_archives(view, args.mode)
    if args.mode != "pull":
        protect_upload()
    view.check(args.mode)
    if args.mode != "push":
        view.receive()
    if args.mode != "pull":
        if view.upload and resolve("HEAD") != tip and view.common == view.head:
            publish_partial(view, remote, ref, args.message)
        elif view.common != view.head or view.upload:
            commit_changes(paths, args.message)
            require_scoped_history(tip, paths)
            git("push", "-u", remote, f"HEAD:{ref}", capture=False)
            print("已上传到云端。")
        else:
            print("没有需要上传的改动。")
    if args.mode != "push" and SKILLS_PATH in paths and not args.no_links:
        if _common.load_local().get("link_skills"):
            if link_skills.main(["--saved", "--prune"]) != 0:
                raise SyncError("档案已同步，但技能链接更新未完成。")
        else:
            print("未保存本机技能链接偏好，跳过链接。")
    print("所选范围同步完成。")
    return 0


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser(description=f"跨电脑同步 {WORKSPACE}/ 下的档案和技能", allow_abbrev=False)
    modes = ap.add_mutually_exclusive_group(required=True)
    for mode, help_text in (("pull", "只下载云端更新"), ("push", "只上传本地改动"),
                            ("both", "合并两端改动并同步一次")):
        modes.add_argument("--" + mode, dest="mode", action="store_const", const=mode, help=help_text)
    ap.add_argument("--scope", metavar="范围", type=parse_scope,
                    help="all（默认，含专家、技能、个人档案、项目档案、待办事项和自定义 agents.json，下载还含文档与 system 系统基座）。"
                         "可单选 bots（专家）、skills（技能）、profile（个人档案）、projects（项目档案）、todos（待办事项），"
                         "或用逗号组合，例如 bots,skills 或 projects,todos。")
    ap.add_argument("--no-links", action="store_true", help="只处理仓库，跳过本机技能链接")
    ap.add_argument("-m", "--message", default="docs: update agent memory", help="提交信息")
    ap.add_argument("-n", "--dry-run", action="store_true", help="仅按本地记录预览，不联网、不提交、不推送")
    args = ap.parse_args()
    paths = args.scope or ALL_PATHS
    if args.mode == "push":
        paths = upload_paths(paths)
    try:
        check_local_layout(paths)
        if args.dry_run:
            preview(args.mode, paths)
            return 0
        if rebase_in_progress():
            raise SyncError("检测到未完成的 git rebase，请先处理冲突再同步。")
        for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "sequencer"):
            if git_path(name).exists():
                raise SyncError(f"检测到未完成的 Git 操作（{name}），请先处理再同步。")
        result = sync_direction(args, paths)
        if result == 0:
            catalog.refresh_index(REPO_DIR)
        return result
    except (SyncError, _common.ConfigError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"Git 操作失败（退出码 {exc.returncode}）：{' '.join(exc.cmd[:4])}", file=sys.stderr)
        if exc.stderr:
            print(exc.stderr.strip(), file=sys.stderr)
        if rebase_in_progress():
            print("请解决冲突并执行 git add <文件> 和 git rebase --continue，或用 git rebase --abort 取消。",
                  file=sys.stderr)
        return exc.returncode or 1


if __name__ == "__main__":
    sys.exit(main())
