"""个人档案的主题文件命名和路径规则，供索引与跨电脑同步共用。"""
import re
import subprocess
from pathlib import Path

from _common import PROFILE_ROOT, ConfigError, is_secret_line


PROFILE = (("个人偏好", "PREFERENCES.md", "preferences"), ("个人记忆", "MEMORY.md", "memory"))
PROFILE_PATHS = tuple(PROFILE_ROOT + "/" + filename for _, filename, _ in PROFILE)
TOPIC_DIRS = tuple(folder for _, _, folder in PROFILE)
TOPIC_PATHS = tuple(PROFILE_ROOT + "/" + folder for folder in TOPIC_DIRS)
# 只为内置主题提供中文名，避免从个人正文或标题提取索引内容。
TOPIC_LABELS = {
    "preferences/collaboration.md": "工作协作",
    "preferences/deliverable-formats.md": "交付格式",
    "memory/background-and-experience.md": "背景与经验",
    "memory/conventions-and-terms.md": "约定与术语",
    "memory/long-term-goals.md": "长期目标",
}
_TOPIC_NAME = re.compile(r"[a-zA-Z0-9\u3400-\u9fff][a-zA-Z0-9\u3400-\u9fff_-]*\.md")


def is_topic_name(name: str) -> bool:
    """只接受单层主题文件。跳过说明、索引、模板和可疑的文件名。"""
    return bool(_TOPIC_NAME.fullmatch(name)) and name.lower() not in {
        "index.md", "readme.md", "template.md",
    } and not is_secret_line(name)


def is_topic_path(path: str) -> bool:
    folder, _, name = path.rpartition("/")
    return folder in TOPIC_PATHS and is_topic_name(name)


def has_tracked_profile(root: Path) -> bool:
    """只查当前仓库的本地 Git 记录。档案可能只存在于暂存区、局部同步基准或上游跟踪记录中。"""
    if not (root / ".git").exists():
        return False
    from _sync_scope import partial_ref

    def query(*args: str, optional: bool = False) -> str:
        result = subprocess.run(["git", *args], cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                encoding="utf-8", errors="replace")
        if result.returncode and not optional:
            raise ConfigError("无法核对 Git 中的个人档案，已停止建档。")
        return result.stdout.rstrip("\n")

    def contains_profile(listing: str) -> bool:
        return any(p in PROFILE_PATHS or is_topic_path(p) for p in listing.split("\0"))

    def resolve(ref: str) -> str:
        return query("rev-parse", "--verify", "--quiet", ref, optional=True)

    head = resolve("HEAD")
    tree = ["--with-tree=" + head] if head else []
    if contains_profile(query("ls-files", "--cached", "-z", *tree, "--", PROFILE_ROOT)):
        return True
    branch = query("symbolic-ref", "--short", "-q", "HEAD", optional=True)
    if not branch:
        return False

    partial = resolve(partial_ref(head, branch)) if head else ""
    upstream = resolve("@{u}") or resolve("refs/remotes/origin/" + branch)
    return any(contains_profile(query("ls-tree", "-rz", "--name-only", revision, "--", PROFILE_ROOT))
               for revision in (partial, upstream) if revision)
