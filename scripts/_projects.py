"""项目架构档案的目录命名和路径规则，供索引与跨电脑同步共用。"""
import re
import subprocess
from pathlib import Path
from typing import Optional

from _common import PROJECTS_ROOT, ConfigError, is_secret_line
from _profile import is_topic_name


PROJECTS_ANCHOR = PROJECTS_ROOT + "/.scope"
PROJECT_ENTRY = "PROJECT.md"
_SLUG_RE = re.compile(r"[a-zA-Z0-9\u3400-\u9fff][a-zA-Z0-9\u3400-\u9fff_-]*")
DEFAULT_PROJECT_TEMPLATE = """# 项目名称

- 状态：在研 / 维护 / 归档
- 角色：负责的模块或职责
- 技术栈：主要语言、框架、存储与基础设施
- 关联仓库：仓库名或模块组成（勿写密钥、账号或内网连接串）

## 一句话定位

说明项目解决的核心业务或技术问题。

## 架构与模块边界

说明核心模块/服务的划分、各自职责与上下游依赖（可用简短列表或 Mermaid 图，不贴源码目录树）。

## 核心链路与数据设计

记录最关键的 1～3 条主流程（如核心请求链路、状态流转、分库/缓存/消息一致性策略）。

## 关键内部设计与取舍

记录仅看代码难以还原的设计背景：
- 当时面临什么业务约束、性能瓶颈或历史包袱？
- 最终采用了什么方案，为什么放弃了其他备选方案？
- 有哪些已知边界、暗坑或不能轻易打破的设计假设？

## 可复用经验

沉淀后续新项目可直接借鉴的设计模式，或关联的专家排障案例与技能。
"""


def is_project_slug(name: str) -> bool:
    """项目目录名：单层代号，不以 . 或 _ 开头，不含密钥特征或保留文件名。"""
    return bool(_SLUG_RE.fullmatch(name)) and name.lower() not in {
        "index.md", "readme.md", "template.md",
    } and not is_secret_line(name)


def is_project_file_name(name: str) -> bool:
    """主卡固定为 PROJECT.md；平级拆分专题复用单层主题命名并避开 project.md 大小写冲突。"""
    if name == PROJECT_ENTRY:
        return True
    return name.lower() != PROJECT_ENTRY.lower() and is_topic_name(name)


def is_project_path(path: str) -> bool:
    """只接受 workspace/projects/<slug>/<file>.md 两层结构。"""
    prefix = PROJECTS_ROOT + "/"
    if not path.startswith(prefix):
        return False
    parts = path[len(prefix):].split("/")
    return len(parts) == 2 and is_project_slug(parts[0]) and is_project_file_name(parts[1])


def project_slug_of(path: str) -> Optional[str]:
    if not is_project_path(path):
        return None
    return path[len(PROJECTS_ROOT) + 1:].split("/", 1)[0]


def has_tracked_project(root: Path, slug: Optional[str] = None) -> bool:
    """核对本地 Git 记录（暂存区、HEAD、局部同步基准与上游引用），防止已跟踪项目误删后被空模板覆盖。"""
    if not (root / ".git").exists():
        return False
    from _sync_scope import partial_ref

    target = f"{PROJECTS_ROOT}/{slug}" if slug else PROJECTS_ROOT

    def query(*args: str, optional: bool = False) -> str:
        result = subprocess.run(["git", *args], cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                encoding="utf-8", errors="replace")
        if result.returncode and not optional:
            raise ConfigError("无法核对 Git 中的项目档案，已停止建档。")
        return result.stdout.rstrip("\n")

    def contains_project(listing: str) -> bool:
        return any(is_project_path(p) and (slug is None or project_slug_of(p) == slug)
                   for p in listing.split("\0") if p)

    def resolve(ref: str) -> str:
        return query("rev-parse", "--verify", "--quiet", ref, optional=True)

    head = resolve("HEAD")
    tree = ["--with-tree=" + head] if head else []
    if contains_project(query("ls-files", "--cached", "-z", *tree, "--", target)):
        return True
    branch = query("symbolic-ref", "--short", "-q", "HEAD", optional=True)
    if not branch:
        return False

    partial = resolve(partial_ref(head, branch)) if head else ""
    upstream = resolve("@{u}") or resolve("refs/remotes/origin/" + branch)
    return any(contains_project(query("ls-tree", "-rz", "--name-only", revision, "--", target))
               for revision in (partial, upstream) if revision)
