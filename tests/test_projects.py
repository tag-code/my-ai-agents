"""验证项目架构档案（workspace/projects/）的建档、索引、按需检索、跨机同步与误删保护。"""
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


class ProjectCatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "workspace").mkdir()
        shutil.copytree(ROOT / "workspace/example-projects", self.root / "workspace/example-projects")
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

    def test_example_projects_never_indexed_or_searched(self):
        self.cli("--write")
        root_index = (self.root / "INDEX.md").read_text(encoding="utf-8")
        self.assertNotIn("workspace/projects/INDEX.md", root_index)
        self.assertFalse((self.root / "workspace/projects").exists())
        self.assertFalse((self.root / "workspace/example-projects/INDEX.md").exists())
        self.assertIn("未找到", self.cli("--search", "架构", "--projects"))

    def test_init_project_topics_index_and_search_isolation(self):
        self.cli("--init-project", "order-center")
        self.cli("--check")
        proj_md = self.root / "workspace/projects/order-center/PROJECT.md"
        proj_idx = self.root / "workspace/projects/INDEX.md"
        self.assertTrue(proj_md.is_file())
        self.assertTrue(proj_idx.is_file())

        # 修改主卡并新增平级拆分专题，同时混入应忽略的杂项文件
        self.write("workspace/projects/order-center/PROJECT.md",
                   "# 订单中心\n## 关键内部设计与取舍\n采用双阶段状态机避免重复扣款。\n")
        self.write("workspace/projects/order-center/idempotency.md",
                   "# 支付回调幂等\n## 设计方案\n唯一流水号落库防重。\n")
        for ignored in (
            "workspace/projects/order-center/README.md",
            "workspace/projects/order-center/TEMPLATE.md",
            "workspace/projects/lower-case/project.md",
            "workspace/projects/order-center/_draft.md",
            "workspace/projects/order-center/notes.txt",
            "workspace/projects/order-center/nested/deep.md",
            "workspace/projects/_hidden/PROJECT.md",
        ):
            self.write(ignored, "私有杂项不应被索引或检索\n")

        self.cli("--check", status=1)
        self.cli("--write")
        self.cli("--check")

        # 重复初始化同名项目时原样保留，不覆盖已有修改或专题
        before = proj_md.read_text(encoding="utf-8")
        self.cli("--init-project", "order-center")
        self.assertEqual(proj_md.read_text(encoding="utf-8"), before)

        root_index = (self.root / "INDEX.md").read_text(encoding="utf-8")
        local_index = proj_idx.read_text(encoding="utf-8")
        self.assertIn("[项目档案索引](workspace/projects/INDEX.md) · 共 1 个项目", root_index)
        self.assertIn("[PROJECT.md](order-center/PROJECT.md)", local_index)
        self.assertIn("[idempotency](order-center/idempotency.md)", local_index)
        for leak in ("双阶段状态机", "唯一流水号", "私有杂项", "README.md", "nested"):
            self.assertNotIn(leak, root_index + local_index)

        # 默认检索与 --profile 不返回项目档案；--projects 只返回位置不回显内部正文
        self.assertIn("未找到", self.cli("--search", "双阶段状态机"))
        self.assertIn("未找到", self.cli("--search", "双阶段状态机", "--profile"))
        self.assertIn("未找到", self.cli("--search", "私有杂项", "--projects"))

        by_slug = self.cli("--search", "order-center", "--projects")
        self.assertEqual(len(by_slug.strip().splitlines()), 2)
        self.assertIn("workspace/projects/order-center/PROJECT.md)", by_slug)
        self.assertIn("workspace/projects/order-center/idempotency.md)", by_slug)

        by_content = self.cli("--search", "order-center 状态机", "--projects")
        self.assertIn("workspace/projects/order-center/PROJECT.md#L3", by_content)
        self.assertNotIn("双阶段状态机", by_content)

        by_heading_and_body = self.cli("--search", "设计方案 流水号", "--projects")
        self.assertIn("workspace/projects/order-center/idempotency.md#L3", by_heading_and_body)
        self.assertNotIn("唯一流水号", by_heading_and_body)

    def test_invalid_slugs_links_and_handwritten_index_are_rejected(self):
        for bad in ("", "_template", ".hidden", "a/b", "README.md"):
            self.cli("--init-project", bad, status=1)

        handwritten = self.write("workspace/projects/INDEX.md", "# 手写说明\n")
        self.write("workspace/projects/demo/PROJECT.md", "# 演示\n")
        self.cli("--write", status=1)
        self.assertEqual(handwritten.read_text(encoding="utf-8"), "# 手写说明\n")

    def test_upgrade_old_repo_without_example_projects_or_forced_index_rebuild(self):
        # 模拟已有使用仓：只升级了 scripts/，没有复制 workspace/example-projects/，且保留着旧版 INDEX.md
        shutil.rmtree(self.root / "workspace/example-projects")
        self.write("workspace/bots/ops/SOUL.md", "# 角色定位：运维\n")
        self.write("workspace/bots/ops/MEMORY.md", "# 记忆\n")
        self.cli("--write")
        old_index = (self.root / "INDEX.md").read_text(encoding="utf-8")
        self.assertNotIn("## 项目档案", old_index)
        # 未创建任何项目前，旧版 INDEX.md 直接通过 --check，无需强制重建
        self.cli("--check")
        # 即使缺少 workspace/example-projects/，也能直接用内置回退模板初始化项目档案
        self.cli("--init-project", "legacy-service")
        self.assertTrue((self.root / "workspace/projects/legacy-service/PROJECT.md").is_file())
        self.cli("--check")


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class ProjectSyncTest(unittest.TestCase):
    setUp = directions.DirectionTest.setUp
    git = directions.DirectionTest.git
    write = directions.DirectionTest.write
    sync = directions.DirectionTest.sync
    publish = directions.DirectionTest.publish

    def init_project(self, slug: str, success: bool = True) -> str:
        target = self.home / "workspace/example-projects"
        if not target.exists():
            shutil.copytree(ROOT / "workspace/example-projects", target)
        proc = subprocess.run(
            [sys.executable, "scripts/catalog.py", "--init-project", slug],
            cwd=str(self.home), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        )
        self.assertEqual(proc.returncode == 0, success, proc.stdout)
        return proc.stdout

    def test_empty_projects_scope_does_not_leak_other_changes(self):
        self.write(self.home, directions.BOT, "unrelated bot edit\n")
        self.write(self.home, "workspace/profile/PREFERENCES.md", "unrelated profile\n")
        preview = self.sync("--push", "--scope", "projects", "-n")
        self.assertNotIn(directions.BOT, preview)
        self.assertNotIn("PREFERENCES.md", preview)
        self.sync("--push", "--scope", "projects")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + directions.BOT), "base")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/profile"), "")

    def test_cross_computer_sync_and_exact_file_filtering(self):
        proj = "workspace/projects/order-center/PROJECT.md"
        topic = "workspace/projects/order-center/state-machine.md"
        self.init_project("order-center")
        self.write(self.home, proj, "# 订单中心\n核心架构说明\n")
        self.write(self.home, topic, "# 状态机\n流转设计\n")
        # 混入不应同步的示例模板、杂项和嵌套目录
        self.write(self.home, "workspace/example-projects/PROJECT.md", "modified template\n")
        self.write(self.home, "workspace/projects/order-center/notes.txt", "local scratch\n")
        self.write(self.home, "workspace/projects/order-center/nested/extra.md", "nested\n")

        preview = self.sync("--push", "-n")
        self.assertIn(proj, preview)
        self.assertIn(topic, preview)
        self.assertNotIn("notes.txt", preview)
        self.assertNotIn("nested", preview)
        self.assertNotIn("example-projects", preview)
        out = self.sync("--push")
        self.assertNotIn("核心架构说明", preview + out)

        # 另一台电脑拉取后自动生成本地项目索引，且云端不含 INDEX.md
        shutil.copytree(self.home / "scripts", self.office / "scripts")
        self.home = self.office
        self.sync("--pull")
        self.assertEqual((self.home / proj).read_text(encoding="utf-8"), "# 订单中心\n核心架构说明\n")
        self.assertEqual((self.home / topic).read_text(encoding="utf-8"), "# 状态机\n流转设计\n")
        idx = self.home / "workspace/projects/INDEX.md"
        self.assertTrue(idx.is_file())
        self.assertIn("state-machine.md", idx.read_text(encoding="utf-8"))
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/projects/INDEX.md"), "")

    def test_whole_project_deletion_guard_and_single_topic_deletion(self):
        proj_a = "workspace/projects/order-center/PROJECT.md"
        topic_a = "workspace/projects/order-center/state-machine.md"
        proj_b = "workspace/projects/ai-gateway/PROJECT.md"
        self.publish(**{proj_a: "# 订单\n", topic_a: "# 状态机\n", proj_b: "# 网关\n"})
        self.sync("--pull")

        # 删除单个拆分专题可在默认 --both 中正常同步
        (self.home / topic_a).unlink()
        self.sync("--both")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", topic_a), "")
        self.assertTrue(self.git(self.cloud, "ls-tree", "HEAD", proj_a))

        # 误删整个项目目录时：--init-project 拒绝用空模板覆盖，批量同步 --scope all 拦截整项目删除
        shutil.rmtree(self.home / "workspace/projects/order-center")
        self.init_project("order-center", success=False)
        for args in (("--push", "-n"), ("--push",), ("--both",)):
            self.assertIn("workspace/projects/order-center", self.sync(*args, success=False))
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + proj_a), "# 订单")

        # 单独指定 --scope projects 时允许确认删除该项目，且不影响另一项目
        self.sync("--push", "--scope", "projects")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/projects/order-center"), "")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + proj_b), "# 网关")

    def test_secret_in_project_file_blocks_upload_without_echoing_secret(self):
        proj = "workspace/projects/pay/PROJECT.md"
        marker = "projSecret" + "Value1234567890"
        unsafe = "api_key" + ' = "' + marker + '"'
        self.write(self.home, proj, f"# 支付网关\n{unsafe}\n")
        err = self.sync("--push", "--scope", "projects", success=False)
        self.assertIn(proj, err)
        self.assertNotIn(marker, err)
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/projects"), "")

    def test_extra_files_and_unignored_index_do_not_block_upgraded_repo_sync(self):
        # 模拟旧使用仓未同步 .gitignore，且 workspace/projects/ 下有无扩展名的随手备忘文件
        self.write(self.home, "workspace/projects/TODO", "scratch note\n")
        self.write(self.home, "workspace/projects/order-center/PROJECT.md", "# 订单\n")
        self.publish(**{"workspace/projects/README": "remote note\n", directions.BOT: "remote bot\n"})
        self.sync("--both")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:workspace/projects/order-center/PROJECT.md"), "# 订单")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/projects/TODO"), "")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/projects/INDEX.md"), "")


if __name__ == "__main__":
    unittest.main()
