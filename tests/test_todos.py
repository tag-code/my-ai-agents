"""验证轻量级跨设备待办事项（workspace/todos/ + system/todos/）：索引隔离、冷热计数、检索脱敏与跨机同步保护。"""
from __future__ import annotations

import contextlib
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

if __package__:
    from . import test_sync_directions as directions
else:
    import test_sync_directions as directions

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import catalog  # noqa: E402


class TodosCatalogTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "workspace").mkdir()
        shutil.copytree(ROOT / "system/todos", self.root / "system/todos")
        patch = mock.patch.object(catalog, "REPO_DIR", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def cli(self, *args: str, status: int = 0) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = catalog.main(list(args))
        self.assertEqual(rc, status, out.getvalue())
        return out.getvalue()

    def test_system_todos_template_never_indexed_or_searched(self) -> None:
        self.cli("--write")
        root_index = (self.root / "INDEX.md").read_text(encoding="utf-8")
        self.assertNotIn("workspace/todos/INDEX.md", root_index)
        self.assertNotIn("## 待办事项", root_index)
        self.assertFalse((self.root / "workspace/todos").exists())
        self.assertFalse((self.root / "system/todos/INDEX.md").exists())
        self.assertIn("未找到", self.cli("--search", "order-center", "--todos"))

    def test_init_todos_counts_archive_and_private_search_isolation(self) -> None:
        self.cli("--init-todos")
        self.cli("--check")
        todos_md = self.root / "workspace/todos/TODOS.md"
        todos_idx = self.root / "workspace/todos/INDEX.md"
        self.assertTrue(todos_md.is_file())
        self.assertTrue(todos_idx.is_file())

        self.write(
            "workspace/todos/TODOS.md",
            "\n".join([
                "# 当前待办事项",
                "<!--",
                "- [ ] [2026-12-01] 注释里的示例不应计入",
                "-->",
                "```markdown",
                "- [ ] [2026-12-01] 代码块里的示例不应计入",
                "```",
                "## 进行中",
                "- [-] [2026-12-29][P1][order-center] 核对支付回调双阶段幂等",
                "## 待处理",
                "- [ ] [2026-12-29][P2][infra] 整理只读 kubeconfig 轮换",
                "- [ ] [2026-02-30] 非法日期忽略",
            ]) + "\n",
        )
        self.write(
            "workspace/todos/archive/2026-12.md",
            "# 2026-12 归档\n- [x] [2026-12-20][P1][order-center] 完成连接池压测与上限收敛\n",
        )
        self.write(
            "workspace/todos/archive/2026-11.md",
            "# 2026-11 归档\n- [x] [2026-11-15] 完成旧日志归档清理\n",
        )
        for ignored in (
            "workspace/todos/scratch.md",
            "workspace/todos/README.md",
            "workspace/todos/archive/notes.md",
            "workspace/todos/archive/2026-13.md",
            "workspace/todos/archive/nested/2026-12.md",
        ):
            self.write(ignored, "- [ ] [2026-12-29] 杂项不应被索引或检索\n")

        self.cli("--check", status=1)
        self.cli("--write")
        self.cli("--check")

        # 重复运行 --init-todos 保留已有文件不变
        before = todos_md.read_text(encoding="utf-8")
        self.cli("--init-todos")
        self.assertEqual(todos_md.read_text(encoding="utf-8"), before)

        root_index = (self.root / "INDEX.md").read_text(encoding="utf-8")
        local_index = todos_idx.read_text(encoding="utf-8")
        self.assertIn("[待办事项索引](workspace/todos/INDEX.md) · 当前未完成 2 项（进行中 1 项），归档 2 个月", root_index)
        self.assertIn("2 项未完成（待处理 1，进行中 1）", local_index)
        self.assertIn("[2026-12](archive/2026-12.md) · 1 项已完成", local_index)
        self.assertIn("[2026-11](archive/2026-11.md) · 1 项已完成", local_index)
        for secret_body in ("双阶段幂等", "kubeconfig", "连接池压测", "杂项不应"):
            self.assertNotIn(secret_body, root_index + local_index)

        # 默认检索、--profile、--projects 均不泄漏待办；--todos 只返回文件与行号，不回显正文
        self.assertIn("未找到", self.cli("--search", "双阶段幂等"))
        self.assertIn("未找到", self.cli("--search", "双阶段幂等", "--profile"))
        self.assertIn("未找到", self.cli("--search", "双阶段幂等", "--projects"))
        self.assertIn("未找到", self.cli("--search", "杂项不应", "--todos"))

        wip = self.cli("--search", "进行中 order-center", "--todos")
        self.assertIn("[当前待办 · 进行中](workspace/todos/TODOS.md) · [L9](workspace/todos/TODOS.md#L9)", wip)
        self.assertNotIn("双阶段幂等", wip)

        done = self.cli("--search", "已完成 连接池", "--todos")
        self.assertIn("[归档 2026-12 · 已完成](workspace/todos/archive/2026-12.md) · [L2]", done)
        self.assertNotIn("连接池压测", done)

        by_month = self.cli("--search", "2026-12", "--todos")
        self.assertIn("[归档 2026-12](workspace/todos/archive/2026-12.md)", by_month)

    def test_populated_template_links_and_handwritten_index_rejected(self) -> None:
        # 模板被误写入真实待办条目时拒绝初始化
        self.write("system/todos/TODOS.md", "# 待办\n- [ ] [2026-12-29] 不应出现在模板中的待办\n")
        out = self.cli("--init-todos", status=1)
        self.assertNotIn("不应出现在模板中的待办", out)
        self.assertFalse((self.root / "workspace/todos").exists())

        # 缺少 system/todos/ 时使用内置默认空模板兜底初始化
        shutil.rmtree(self.root / "system/todos")
        self.cli("--init-todos")
        self.assertTrue((self.root / "workspace/todos/TODOS.md").is_file())

        # 手写 INDEX.md 受保护不被覆盖
        handwritten = self.write("workspace/todos/INDEX.md", "# 手写说明\n")
        self.cli("--write", status=1)
        self.assertEqual(handwritten.read_text(encoding="utf-8"), "# 手写说明\n")


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class TodosSyncTest(unittest.TestCase):
    setUp = directions.DirectionTest.setUp
    git = directions.DirectionTest.git
    write = directions.DirectionTest.write
    sync = directions.DirectionTest.sync
    publish = directions.DirectionTest.publish

    def init_todos(self, success: bool = True) -> str:
        target = self.home / "system/todos"
        if not target.exists():
            shutil.copytree(ROOT / "system/todos", target)
        proc = subprocess.run(
            [sys.executable, "scripts/catalog.py", "--init-todos"],
            cwd=str(self.home), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        )
        self.assertEqual(proc.returncode == 0, success, proc.stdout)
        return proc.stdout

    def test_cross_computer_sync_and_exact_file_filtering(self) -> None:
        active = "workspace/todos/TODOS.md"
        arch = "workspace/todos/archive/2026-12.md"
        self.init_todos()
        self.write(self.home, active, "# 待办\n- [-] [2026-12-29][P1] 推进核心改造\n")
        self.write(self.home, arch, "# 2026-12\n- [x] [2026-12-28] 完成脚本拆分\n")
        # 混入不应同步的杂项
        self.write(self.home, "workspace/todos/scratch.md", "scratch\n")
        self.write(self.home, "workspace/todos/archive/2026-99.md", "invalid month\n")
        self.write(self.home, "workspace/todos/archive/nested/2026-12.md", "nested\n")

        preview = self.sync("--push", "--scope", "todos", "-n")
        self.assertIn(active, preview)
        self.assertIn(arch, preview)
        for excluded in ("scratch.md", "2026-99.md", "nested", "INDEX.md", "推进核心改造"):
            self.assertNotIn(excluded, preview)
        out = self.sync("--push", "--scope", "todos")
        self.assertNotIn("推进核心改造", out)

        # 另一台电脑拉取后自动生成本地待办索引，且云端不含 INDEX.md
        shutil.copytree(self.home / "scripts", self.office / "scripts")
        self.home = self.office
        self.sync("--pull")
        self.assertIn("推进核心改造", (self.home / active).read_text(encoding="utf-8"))
        self.assertIn("完成脚本拆分", (self.home / arch).read_text(encoding="utf-8"))
        idx = self.home / "workspace/todos/INDEX.md"
        self.assertTrue(idx.is_file())
        self.assertIn("2026-12.md", idx.read_text(encoding="utf-8"))
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/todos/INDEX.md"), "")

    def test_mass_deletion_guard_and_secret_redaction(self) -> None:
        active = "workspace/todos/TODOS.md"
        self.init_todos()
        self.write(self.home, active, "# 待办\n- [ ] [2026-12-29] 跨设备跟进事项\n")
        self.sync("--push")

        # 含疑似密钥时阻止上传且不回显密钥原文
        secret_val = "ghp_" + "s" * 36
        self.write(self.home, active, f"# 待办\n- [ ] [2026-12-29] {secret_val}\n")
        err = self.sync("--push", "--scope", "todos", success=False)
        self.assertIn("密钥", err)
        self.assertNotIn(secret_val, err)

        # 恢复正常文本后模拟误删整个 workspace/todos/：--init-todos 与批量 --scope all 均应拦截
        shutil.rmtree(self.home / "workspace/todos")
        self.init_todos(success=False)
        blocked = self.sync("--push", success=False)
        self.assertIn("workspace/todos", blocked)

        # 显式指定 --scope todos 时允许确认清空待办
        self.sync("--push", "--scope", "todos")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/todos"), "")


if __name__ == "__main__":
    unittest.main()
