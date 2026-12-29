"""按档案类别比较、下载 Git 树。局部更新不提交，也不改动其他目录。"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
from typing import List, Sequence, Set

import _common
import catalog
from _common import BOTS_PATH, PROFILE_ROOT, PROJECTS_ROOT, SKILLS_PATH, TODOS_ROOT, WORKSPACE, git
from scan_secrets import scan_diff_text


PROTECTED_DIRS = ("scripts", "docs", "system")
ARCHIVE_DIRS = (BOTS_PATH, SKILLS_PATH)


def upload_paths(paths: Sequence[str]) -> List[str]:
    """使用仓的上传白名单。文档、模板仍可从远端接收。"""
    return [p for p in paths if p.startswith(WORKSPACE + "/")]


class SyncError(Exception):
    """需要保留现场并告知用户的同步问题。"""


def names(*args: str) -> Set[str]:
    return set(filter(None, git(*args).stdout.split("\0")))


def changes(old: str, new: str, paths: Sequence[str] = ()) -> Set[str]:
    return names("diff", "--no-renames", "--name-only", "-z", old, new, "--", *paths)


def existing_paths(paths: Sequence[str], *, include_deleted: bool = True, base: str = "HEAD") -> List[str]:
    # 即使整个目录已删除，也要把之前跟踪的内容纳入删除清单。
    if include_deleted and resolve(base):
        roots = names("ls-tree", "--name-only", "-z", base, "--", *paths)
    else:
        tracked = names("ls-files", "-z", "--", *paths)
        roots = tracked | {p for p in (*ARCHIVE_DIRS, *PROTECTED_DIRS)
                           if p in paths and any(name.startswith(p + "/") for name in tracked)}
    return [p for p in paths if p in roots or os.path.lexists(str(_common.REPO_DIR / p))]


def index_tree(base: str, *command: str, staged: Sequence[str] = ()) -> str:
    """用临时索引生成树，保留用户的暂存区。"""
    with tempfile.TemporaryDirectory(prefix="agents-index-") as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))

        def run(*args: str) -> str:
            return subprocess.check_output(["git", *args], env=env, cwd=str(_common.REPO_DIR),
                                           encoding="utf-8").strip()

        run("read-tree", base)
        if staged:
            # 保留用户在选定范围内显式暂存的新增文件，包括 git add -f 的文件。
            entries = subprocess.check_output(
                ["git", "--literal-pathspecs", "ls-files", "--stage", "-z", "--", *staged],
                cwd=str(_common.REPO_DIR))
            subprocess.run(["git", "update-index", "-z", "--index-info"], input=entries,
                           env=env, cwd=str(_common.REPO_DIR), check=True)
        if command:
            run(*command)
        return run("write-tree")


def workspace(base: str, paths: Sequence[str]) -> str:
    selected = existing_paths(paths, base=base)
    if not selected:
        return base
    staged = names("diff", "--cached", "--no-renames", "--diff-filter=A", "--name-only", "-z", "--", *selected)
    return index_tree(base, "add", "-A", "--", *selected, staged=sorted(staged))


def overlay(base: str, source: str, paths: Sequence[str]) -> str:
    """将 source 指定部分叠到 base 上，其他部分保持不变。"""
    changed = changes(base, source, paths)
    # 精确选择的个人档案不能扩展为整个个人档案目录。
    roots = [p for p in paths if p in changed or any(f.startswith(p + "/") for f in changed)]
    if not roots:
        return base
    return index_tree(base, "restore", "--staged", "--source=" + source, "--", *roots)


def apply_files(old: str, new: str, files: Set[str], target: Path) -> None:
    """git apply 在写入前检查完整补丁，拒绝覆盖本地文件或部分应用。"""
    if not files:
        return
    patch = subprocess.check_output(
        ["git", "--literal-pathspecs", "diff", "--binary", "--no-renames", "--no-ext-diff",
         "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/", old, new, "--", *sorted(files)],
        cwd=str(_common.REPO_DIR))
    subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], input=patch,
                   cwd=str(target), check=True)


def require_scoped_history(remote: str, paths: Sequence[str], tip: str = "HEAD") -> None:
    """推送的是提交历史，连被后续提交撤销的范围外文件也不能带上。"""
    revisions = remote + ".." + tip if remote else tip
    files = names("log", "--format=", "--name-only", "-z", "--no-renames",
                  "-m", "--root", revisions)
    protected = sorted(p for p in files if p.split("/", 1)[0] in PROTECTED_DIRS)
    if protected:
        raise SyncError("待推送历史包含受保护目录的改动，已停止上传，未改写提交：" + "、".join(protected))
    # 只有专家和技能可按目录授权。注册表和个人档案必须逐个文件精确匹配。
    allowed = set(upload_paths(paths))
    folders = tuple(p + "/" for p in ARCHIVE_DIRS if p in allowed)
    outside = sorted(p for p in files if p not in allowed and not p.startswith(folders))
    if outside:
        raise SyncError("待推送的提交含范围外文件，已停止上传：" + "、".join(outside))
    if files:
        # 旧提交可能来自未启用提交钩子的设备。扫描每次新增的内容，而非只比对最终版本。
        patch = git("log", "--format=", "-p", "-U0", "--no-color", "--no-renames",
                    "--no-ext-diff", "--no-textconv", "-m", "--root", revisions).stdout
        if scan_diff_text(patch):
            raise SyncError("待推送历史包含疑似密钥，已停止上传。请检查本地提交，原文已隐藏。")


def resolve(ref: str) -> str:
    return git("rev-parse", "--verify", "--quiet", ref, check=False).stdout.strip()


def partial_ref(head: str, branch: str) -> str:
    return f"refs/my-ai-agents/partial/{head}/{branch}"


def describe(label: str, old: str, new: str, paths: Sequence[str]) -> None:
    summary = git("diff", "--name-status", "--no-renames", old, new, "--", *paths).stdout
    if summary:
        print(label + "（A 新增 / M 修改 / D 删除）：\n" + summary, end="")


def check_rebase_paths(head: str, remote: str, paths: Sequence[str]) -> None:
    """rebase 不支持 --no-overwrite-ignore，先检查同名及文件与目录相互替换的情况。"""
    ignored = names("ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", *paths)
    if not ignored:
        return
    additions = ("--no-renames", "--diff-filter=A", "--name-only", "-z")
    added = names("diff", *additions, head, remote, "--", *paths)
    # 本地中间提交可能先添加再删除同一路径，重放时也会覆盖当前的忽略文件。
    added.update(names("log", "--format=", "-m", *additions, remote + ".." + head, "--", *paths))
    ignore_case = git("config", "--bool", "core.ignorecase", check=False).stdout.strip() == "true"
    key = str.casefold if ignore_case else str
    targets = {key(path) for path in added}
    parents = {p.as_posix() for path in targets for p in Path(path).parents}
    blocked = {path for path in ignored if key(path) in targets or key(path) in parents
               or any(p.as_posix() in targets for p in Path(key(path)).parents)}
    if blocked:
        raise SyncError("双向同步可能覆盖本地被忽略的文件，已停止同步：" + "、".join(sorted(blocked)))


class Comparison:
    """同一分支发生跨范围更新时，记录已接收部分的基准树，避免下次反向上传。"""

    def __init__(self, branch: str, remote: str, paths: Sequence[str], *, both: bool = False):
        self.head = resolve("HEAD")
        self.remote = remote
        self.paths = paths
        self.common = git("merge-base", self.head, remote).stdout.strip()
        self.marker = partial_ref(self.head, branch)
        self.partial = resolve(self.marker)
        self.base = self.partial or self.common
        # 局部下载的新文件尚未进入 HEAD。以已接收的树建索引，防止忽略规则将它们误判为删除。
        # 双向同步时文档和模板只接收远端更新，保留基准树中的版本。
        self.local = workspace(self.partial or self.head, upload_paths(paths) if both else paths)
        self.arrivals = changes(self.base, remote, paths)
        self.edits = changes(self.base, self.local, paths)
        different = changes(self.local, remote, paths)
        self.download = self.arrivals & different
        self.upload = self.edits & different
        self.stash_index = False

    def check(self, mode: str) -> None:
        conflicts = self.download & self.upload
        staged = names("diff", "--cached", "--no-renames", "--name-only", "-z", "--", *self.paths)
        # 禁止覆盖仅存在于索引中的版本，包括暂存后又撤销的工作区修改。
        unstaged = names("diff", "--no-renames", "--name-only", "-z", "--", *self.paths)
        conflicts.update(staged & (self.arrivals | unstaged))
        if conflicts:
            raise SyncError("文件冲突，请先核对本地和云端版本：" + "、".join(sorted(conflicts)))
        if mode == "push" and self.download:
            raise SyncError("云端有尚未接收的改动，请先下载或选择双向同步。")
        if self.common != self.head and self.common != self.remote:
            outside = changes(self.common, self.remote) - self.arrivals
            if mode != "both" or self.partial or outside:
                raise SyncError("分支已分叉，无法在当前方向和范围内合并。请核对两端提交。")
            check_rebase_paths(self.head, self.remote, self.paths)
            dirty = set(git("status", "--porcelain", "--untracked-files=no").stdout.splitlines())
            # 只有未暂存的生成索引有变化时，rebase 可临时保存它们，成功后按新档案刷新。
            indices = {
                " M INDEX.md",
                f" M {PROFILE_ROOT}/INDEX.md",
                f" M {PROJECTS_ROOT}/INDEX.md",
                f" M {TODOS_ROOT}/INDEX.md",
            }
            if dirty and dirty <= indices and catalog.update_index(_common.REPO_DIR, check=True):
                self.stash_index = True
            elif dirty:
                raise SyncError("分支已分叉且有未提交修改，请先保存修改再双向同步。")

    def receive(self) -> None:
        if self.common != self.head:
            if self.common != self.remote:
                # 仅 --both 且分叉两侧都在范围内、工作区干净时才可重放本地提交。
                flag = "--autostash" if self.stash_index else "--no-autostash"
                git("rebase", flag, self.remote, capture=False)
            return
        updated = overlay(self.base, self.remote, self.paths)
        remaining = changes(updated, self.remote)
        moved = changes(self.head, updated)
        if not remaining and not self.partial and not (self.arrivals & self.edits):
            # 整个远端增量都在本次范围内，直接快进，保留范围外的本地修改。
            if self.head != self.remote:
                git("merge", "--ff-only", "--no-overwrite-ignore", self.remote, capture=False)
            return
        if not remaining and moved:
            staged = names("diff", "--cached", "--no-renames", "--name-only", "-z")
            if staged & moved:
                raise SyncError("局部更新涉及已暂存文件，请先处理：" + "、".join(sorted(staged & moved)))
        apply_files(self.base, self.remote, self.download, _common.REPO_DIR)
        if remaining:
            if moved:
                git("update-ref", self.marker, updated)
                print("已按范围更新。其余文件保持原样，局部更新暂时显示为工作区改动，请继续用 sync.py 同步。")
            elif self.partial:
                # 云端撤销了之前的局部变更，当前工作区重新与 HEAD 对齐。
                git("update-ref", "-d", self.marker)
            return
        # 先前的局部下载已在工作区，只对齐这些路径的索引，保留其他暂存项。
        if moved:
            git("--literal-pathspecs", "restore", "--source=" + self.remote, "--staged", "--", *sorted(moved))
        git("merge", "--ff-only", "--no-overwrite-ignore", self.remote, capture=False)
        git("update-ref", "-d", self.marker)
