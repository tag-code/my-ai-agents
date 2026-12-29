#!/usr/bin/env python3
"""按方向和范围同步 workspace/ 下的档案。上传前备份并还原 scripts/、docs/、templates/ 的已跟踪改动。

python scripts/sync.py --pull|--push|--both [--scope all|bots,skills|profile|projects] [-n]
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, NamedTuple, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402
import catalog  # noqa: E402
from _common import (  # noqa: E402
    AGENTS_PATH, BOTS_PATH, PROFILE_ROOT, PROJECTS_ROOT, REPO_DIR, SKILLS_PATH, WORKSPACE, git, setup_console,
)
from _profile import PROFILE_PATHS, TOPIC_PATHS, is_topic_path  # noqa: E402
from _projects import PROJECTS_ANCHOR, is_project_path, is_project_slug, project_slug_of  # noqa: E402
import link_skills  # noqa: E402
from _sync_scope import (  # noqa: E402
    ARCHIVE_DIRS, PROTECTED_DIRS, Comparison, SyncError,
    apply_files, changes, describe, existing_paths, names, overlay, partial_ref, require_scoped_history,
    resolve, upload_paths, workspace,
)
import lint_bot  # noqa: E402
import scan_secrets  # noqa: E402

SYNC_PATHS = [*ARCHIVE_DIRS, AGENTS_PATH]
# 个人档案和项目档案按合规文件同步，由 checked_local_paths 和 checked_remote_paths 补齐。
ALL_PATHS = [*SYNC_PATHS, *PROFILE_PATHS, PROJECTS_ANCHOR, "docs", "templates"]


def parse_scope(value: str) -> List[str]:
    """先选下载范围，上传时再排除受保护目录。"""
    scopes = {
        "all": ALL_PATHS,
        "bots": [BOTS_PATH],
        "skills": [SKILLS_PATH],
        "profile": PROFILE_PATHS,
        "projects": [PROJECTS_ANCHOR],
    }
    parts = [token.strip() for token in value.split(",")]
    if any(part not in scopes for part in parts) or len(parts) != len(set(parts)):
        raise argparse.ArgumentTypeError("范围只能是 all、bots、skills、profile、projects 或其逗号组合，不可重复。")
    return list(dict.fromkeys(path for part in parts for path in scopes[part]))


def check_local_layout(paths: List[str]) -> None:
    """同步前检查目录，避免把整个工作区缺失误判为主动删除。"""
    _common.check_workspace(REPO_DIR)
    if not (REPO_DIR / WORKSPACE).is_dir() and resolve("HEAD:" + WORKSPACE):
        raise SyncError(f"本地缺少 {WORKSPACE}/，已停止同步，请检查档案目录。")
    for folder in ARCHIVE_DIRS:
        if folder not in paths:
            continue
        directory = REPO_DIR / folder
        if _common.is_link(directory) or (directory.exists() and not directory.is_dir()):
            raise SyncError(f"{folder} 必须是普通目录，不能是链接或其他文件。")
    registry = REPO_DIR / AGENTS_PATH
    if AGENTS_PATH in paths and (_common.is_link(registry) or (registry.exists() and not registry.is_file())):
        raise SyncError(f"{AGENTS_PATH} 必须是普通文件。")


def checked_local_paths(paths: List[str], branch: str = "") -> List[str]:
    """联网前检查个人档案与项目档案。只选具体合规文件，不把整个目录传给 git add 或 restore。"""
    has_profile = bool(set(PROFILE_PATHS).intersection(paths))
    has_projects = PROJECTS_ANCHOR in paths
    if not has_profile and not has_projects:
        return paths
    head = resolve("HEAD")
    partial = resolve(partial_ref(head, branch)) if branch and head else ""
    tree = ["--with-tree=" + (partial or head)] if head else []
    scan_roots: List[str] = []
    if has_profile:
        for folder in (PROFILE_ROOT, *TOPIC_PATHS):
            directory = REPO_DIR / folder
            if _common.is_link(directory) or (directory.exists() and not directory.is_dir()):
                raise SyncError("个人档案目录不能是链接或其他文件。")
        scan_roots.extend(TOPIC_PATHS)
    if has_projects:
        projects_dir = REPO_DIR / PROJECTS_ROOT
        if _common.is_link(projects_dir) or (projects_dir.exists() and not projects_dir.is_dir()):
            raise SyncError("项目档案目录不能是链接或其他文件。")
        if os.path.lexists(str(REPO_DIR / PROJECTS_ANCHOR)):
            raise SyncError(f"项目档案目录存在保留路径冲突：{PROJECTS_ANCHOR}")
        if projects_dir.is_dir():
            for sub in sorted(projects_dir.iterdir()):
                if is_project_slug(sub.name) and _common.is_link(sub):
                    raise SyncError("项目档案目录不能是链接。")
        if projects_dir.exists() or head:
            scan_roots.append(PROJECTS_ROOT)

    discovered = (
        names("ls-files", "-z", "--cached", "--others", "--exclude-standard", *tree, "--", *scan_roots)
        if scan_roots else set()
    )
    extra: List[str] = []

    if has_profile:
        topics = {path for path in discovered if is_topic_path(path)}
        for path in (*PROFILE_PATHS, *sorted(topics)):
            file = REPO_DIR / path
            if not os.path.lexists(str(file)):
                continue
            if _common.is_link(file) or not file.is_file():
                raise SyncError(f"个人档案必须是普通文件：{path}")
            if _common.find_secrets(_common.read_text(file).splitlines()):
                raise SyncError(f"个人档案 {path} 含疑似密钥，已停止同步，原文已隐藏。")
        extra.extend(sorted(topics.difference(paths)))

    if has_projects:
        proj_files = {path for path in discovered if is_project_path(path)}
        for path in sorted(proj_files):
            slug = project_slug_of(path)
            sub = REPO_DIR / PROJECTS_ROOT / (slug or "")
            if os.path.lexists(str(sub)) and (_common.is_link(sub) or not sub.is_dir()):
                raise SyncError("项目档案目录不能是链接或其他文件。")
            file = REPO_DIR / path
            if not os.path.lexists(str(file)):
                continue
            if _common.is_link(file) or not file.is_file():
                raise SyncError(f"项目档案必须是普通文件：{path}")
            if _common.find_secrets(_common.read_text(file).splitlines()):
                raise SyncError(f"项目档案 {path} 含疑似密钥，已停止同步，原文已隐藏。")
        extra.extend(sorted(proj_files.difference(paths)))

    return paths + extra


def checked_remote_paths(paths: List[str], revision: str) -> List[str]:
    """检查远端目录、正文以及仅在远端出现的条目在本地有无同名冲突。"""
    if not revision:
        return paths
    topics = set()
    proj_files = set()
    profile = bool(set(PROFILE_PATHS).intersection(paths))
    projects = PROJECTS_ANCHOR in paths
    selected = [p for p in SYNC_PATHS if p in paths]
    if profile:
        selected.extend([PROFILE_ROOT, *(p + "/" for p in TOPIC_PATHS)])
    if projects:
        selected.append(PROJECTS_ROOT)
    # -t 同时列出父目录自身，末尾的 / 只展开一层。
    entries = git("ls-tree", "-tz", revision, "--", WORKSPACE, *selected).stdout
    if not entries and resolve("HEAD:" + WORKSPACE):
        raise SyncError(f"云端缺少 {WORKSPACE}/，已停止同步，请核对远端和分支。")
    remote_has_projects = False
    for entry in filter(None, entries.split("\0")):
        metadata, path = entry.split("\t", 1)
        if path == WORKSPACE or (path in ARCHIVE_DIRS and path in paths):
            if not metadata.startswith("040000 tree "):
                raise SyncError(f"云端 {path} 必须是普通目录，不能是链接或其他文件。")
        if path == AGENTS_PATH and path in paths and not metadata.startswith("100"):
            raise SyncError(f"云端 {path} 必须是普通文件。")
        if projects and path == PROJECTS_ROOT:
            if not metadata.startswith("040000 tree "):
                raise SyncError("云端项目档案目录不能是链接或其他文件。")
            remote_has_projects = True
            continue
        if not profile:
            continue
        if path in (PROFILE_ROOT, *TOPIC_PATHS) and not metadata.startswith("040000 tree "):
            raise SyncError("云端个人档案目录不能是链接或其他文件。")
        if is_topic_path(path):
            if path not in paths and os.path.lexists(str(REPO_DIR / path)):
                raise SyncError(f"本地已有同名目录或未纳入同步的文件：{path}")
            topics.add(path)
        elif path not in PROFILE_PATHS:
            continue
        if not metadata.startswith("100"):
            raise SyncError(f"云端个人档案必须是普通文件：{path}")
        text = git("cat-file", "blob", revision + ":" + path).stdout
        if _common.find_secrets(text.splitlines()):
            raise SyncError(f"云端个人档案 {path} 含疑似密钥，已停止同步，原文已隐藏。")

    if projects and remote_has_projects:
        proj_entries = git("ls-tree", "-rtz", revision, "--", PROJECTS_ROOT).stdout
        non_tree_slugs = set()
        for entry in filter(None, proj_entries.split("\0")):
            metadata, path = entry.split("\t", 1)
            if path == PROJECTS_ANCHOR:
                raise SyncError(f"云端项目档案存在保留路径冲突：{path}")
            rel = path[len(PROJECTS_ROOT) + 1:] if path.startswith(PROJECTS_ROOT + "/") else ""
            if path == PROJECTS_ROOT:
                if not metadata.startswith("040000 tree "):
                    raise SyncError("云端项目档案目录不能是链接或其他文件。")
                continue
            if "/" not in rel and is_project_slug(rel):
                if metadata.startswith("120000"):
                    raise SyncError("云端项目档案目录不能是链接。")
                if not metadata.startswith("040000 tree "):
                    non_tree_slugs.add(rel)
                continue
            if not is_project_path(path):
                continue
            if project_slug_of(path) in non_tree_slugs or not metadata.startswith("100"):
                raise SyncError(f"云端项目档案必须是普通文件：{path}")
            if path not in paths and os.path.lexists(str(REPO_DIR / path)):
                local_parent = (REPO_DIR / path).parent
                if _common.is_link(local_parent) or not local_parent.is_dir():
                    raise SyncError("项目档案目录不能是链接或其他文件。")
                raise SyncError(f"本地已有同名目录或未纳入同步的文件：{path}")
            slug = project_slug_of(path)
            local_sub = REPO_DIR / PROJECTS_ROOT / (slug or "")
            if os.path.lexists(str(local_sub)) and (_common.is_link(local_sub) or not local_sub.is_dir()):
                raise SyncError("项目档案目录不能是链接或其他文件。")
            text = git("cat-file", "blob", revision + ":" + path).stdout
            if _common.find_secrets(text.splitlines()):
                raise SyncError(f"云端项目档案 {path} 含疑似密钥，已停止同步，原文已隐藏。")
            proj_files.add(path)

    return paths + sorted(topics.difference(paths)) + sorted(proj_files.difference(paths))


def archive_roots(files: Set[str]) -> Set[str]:
    """每位专家、每个技能、每个项目独立判断。个人档案只统计原文，忽略生成索引。"""
    roots = set()
    for path in files:
        if path in PROFILE_PATHS or is_topic_path(path):
            roots.add(PROFILE_ROOT)
            continue
        slug = project_slug_of(path)
        if slug is not None:
            roots.add(f"{PROJECTS_ROOT}/{slug}")
            continue
        parts = path.split("/", 3)
        if len(parts) == 4 and "/".join(parts[:2]) in ARCHIVE_DIRS and not parts[2].startswith("_"):
            roots.add("/".join(parts[:3]))
    return roots


def protect_archives(view: Comparison, mode: str) -> None:
    """批量同步不得整份删除档案。保留单独指定某一类时的删除行为。"""
    selected = set(view.paths).intersection((*ARCHIVE_DIRS, PROFILE_PATHS[0], PROJECTS_ANCHOR))
    if len(selected) < 2 or not archive_roots(view.download | view.upload):
        return

    def files(tree: str) -> Set[str]:
        return names("ls-tree", "-rz", "--name-only", tree, "--", *ARCHIVE_DIRS, PROFILE_ROOT, PROJECTS_ROOT)

    local, remote = files(view.local), files(view.remote)
    for target, before, source, changeset in (
        ("本地", local, remote, view.download if mode != "push" else set()),
        ("云端", remote, local, view.upload if mode != "pull" else set()),
    ):
        if not changeset:
            continue
        after = (before - changeset) | (source & changeset)
        removed = archive_roots(before) - archive_roots(after)
        if removed:
            raise SyncError(f"本次同步会整份删除{target}档案，已停止：" + "、".join(sorted(removed))
                            + "。请核对是否误删。确认删除后再单独同步对应类别。")


def git_path(name: str) -> Path:
    p = Path(git("rev-parse", "--git-path", name).stdout.strip())
    return p if p.is_absolute() else (REPO_DIR / p)


def rebase_in_progress() -> bool:
    return git_path("rebase-merge").exists() or git_path("rebase-apply").exists()


def backup_protected(paths: List[str]) -> Path:
    """只备份目标路径，分别保存暂存区和工作区版本，不把其他档案带进备份。"""
    patches = {}
    for name, flags in (("staged", ["--cached"]), ("worktree", [])):
        patch = subprocess.check_output(
            ["git", "--literal-pathspecs", "diff", "--binary", "--no-renames", "--no-ext-diff",
             "--no-textconv", "--no-color", "--src-prefix=a/", "--dst-prefix=b/", *flags, "--", *paths],
            cwd=str(REPO_DIR))
        if any(_common.is_secret_line(line) for line in patch.decode("utf-8", errors="replace").splitlines()):
            raise SyncError("受保护文件的补丁含疑似密钥，已停止上传，未写备份或还原文件。")
        patches[name] = patch
    if not any(patches.values()):
        raise SyncError("受保护文件未生成有效备份，已停止上传。")
    parent = git_path("my-ai-agents-backups")
    if _common.is_link(parent):
        raise SyncError("备份目录不能是链接，已停止上传。")
    parent.mkdir(mode=0o700, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="protected-", dir=str(parent)))
    for name, patch in patches.items():
        (backup / (name + ".patch")).write_bytes(patch)
    return backup


def protect_upload(*, preview_only: bool = False) -> None:
    """只在使用仓上传前处理误改。预览不写入，未跟踪文件保留在原处。"""
    diff = ("diff", "--no-renames", "--name-only", "-z")
    staged = names(*diff, "--cached", "--", *PROTECTED_DIRS)
    changed = names(*diff, "--", *PROTECTED_DIRS)
    untracked = names("ls-files", "--others", "--exclude-standard", "-z", "--", *PROTECTED_DIRS)
    head = resolve("HEAD")
    branch = git("symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()
    partial = resolve(partial_ref(head, branch)) if head and branch else ""
    if partial:
        # 局部下载的文件可能尚未进入 HEAD，应按已接收的版本检查。
        received = changes(head, partial, PROTECTED_DIRS)
        if received:
            folders = sorted({p.split("/", 1)[0] for p in received})
            local = workspace(partial, folders)
            conflicts = received & (staged | changes(partial, local, folders))
            if conflicts:
                raise SyncError("局部下载的受保护文件又有改动，已保留原状，请先核对：" + "、".join(sorted(conflicts)))
        changed -= received
        untracked -= received
    if untracked:
        print("提醒：受保护目录的未跟踪文件只保留在本地，不上传：" + "、".join(sorted(untracked)))
    paths = sorted(staged | changed)
    if not paths:
        return
    print("提醒：受保护目录有改动，不会上传：" + "、".join(paths), flush=True)
    if preview_only:
        print("预览未改动文件。正式上传时会先备份再还原，新增文件保留在本地。")
        return
    if not head or names("ls-files", "--unmerged", "-z"):
        raise SyncError("没有可还原的提交或存在未解决的冲突，已停止上传。")
    # git add -N 也会让工作区差异包含新文件。以 HEAD 为准，避免误删。
    original = names("ls-tree", "-r", "--name-only", "-z", head, "--", *PROTECTED_DIRS)
    added = set(paths) - original
    deleted = names(*diff, "--cached", "--diff-filter=D", "--", *PROTECTED_DIRS)
    for name in paths:
        file = REPO_DIR / name
        for parent in reversed(Path(name).parents):
            directory = REPO_DIR / parent
            if _common.is_link(directory) or (directory.exists() and not directory.is_dir()):
                raise SyncError(f"受保护目录存在路径冲突，已停止上传，未还原：{parent}")
        if (name in deleted and os.path.lexists(file)) or file.is_dir():
            raise SyncError(f"受保护路径与本地文件或目录冲突，已停止上传，未还原：{name}")
    backup = backup_protected(paths)
    print(f"受保护文件备份目录：{backup}", flush=True)
    # 新增文件在 HEAD 中没有原版，只取消暂存，不删除工作区中的文件。
    if added:
        git("--literal-pathspecs", "restore", "--source=HEAD", "--staged", "--", *sorted(added))
    tracked = sorted(set(paths) - added)
    if tracked:
        git("--literal-pathspecs", "restore", "--source=HEAD", "--staged", "--worktree", "--", *tracked)
    print("已还原受保护目录的已跟踪文件。新增文件仅保留在本地。")


def run_archive_lint(paths: List[str]) -> int:
    checked_local_paths(paths)
    if not set(paths).intersection(SYNC_PATHS):
        return 0
    old_agents = _common.AGENTS_FILE
    old_bots, old_skills = lint_bot.BOTS_DIR, lint_bot.SKILLS_DIR
    try:
        _common.AGENTS_FILE = REPO_DIR / AGENTS_PATH
        if AGENTS_PATH in paths and _common.AGENTS_FILE.is_file():
            try:
                _common.load_agents()
                print(f"[{AGENTS_PATH}]\n  ✓ 通过")
            except _common.ConfigError as exc:
                print(f"[{AGENTS_PATH}]\n  ✗ {exc}")
                return 1
        lint_bot.BOTS_DIR = REPO_DIR / BOTS_PATH
        lint_bot.SKILLS_DIR = REPO_DIR / SKILLS_PATH
        return lint_bot.main([], scope=[Path(p).name for p in ARCHIVE_DIRS if p in paths])
    finally:
        _common.AGENTS_FILE = old_agents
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
                    help="all（默认，含专家、技能、个人档案、项目档案和 agents.json，下载还含文档和模板）。"
                         "可单选 bots（专家）、skills（技能）、profile（个人档案）、projects（项目档案），"
                         "或用逗号组合，例如 bots,skills。")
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
