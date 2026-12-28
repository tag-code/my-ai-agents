"""在临时档案库验证动态清单，不访问本机设置。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import catalog


class TestCatalog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def listing(self):
        out = io.StringIO()
        with mock.patch.object(catalog, "REPO_DIR", self.root), contextlib.redirect_stdout(out):
            self.assertEqual(catalog.main([]), 0)
        return out.getvalue()

    def test_listing_explains_how_to_create_a_missing_index_without_writing_it(self):
        (self.root / "workspace").mkdir()
        listing = self.listing()
        self.assertIn("python scripts/catalog.py --write", listing)
        self.assertNotIn("](INDEX.md)", listing)
        self.assertFalse((self.root / "INDEX.md").exists())
        catalog.update_index(self.root)
        self.assertIn("](INDEX.md)", self.listing())

    def test_updates_as_entries_change(self):
        self.assertIn("INDEX.md", self.listing())
        soul = self.write("workspace/bots/dev/SOUL.md", "# 角色定位：开发工程师\n其余人设")
        self.write("workspace/bots/dev/MEMORY.md", "记忆正文")
        skill = self.write("workspace/skills/lint/SKILL.md",
                           "---\nname: lint\ndescription: >\n  检查\n  脚本\n---\n技能正文")
        before = set(self.root.rglob("*"))
        result = self.listing()
        self.assertEqual(before, set(self.root.rglob("*")))
        for expected in ("开发工程师", "workspace/bots/dev/SOUL.md", "workspace/bots/dev/MEMORY.md",
                         "检查 脚本", "workspace/skills/lint/SKILL.md"):
            self.assertIn(expected, result)
        for excluded in ("记忆正文", "其余人设", "技能正文", str(self.root)):
            self.assertNotIn(excluded, result)
        soul.write_text("# 新标题", encoding="utf-8")
        skill.unlink()
        updated = self.listing()
        self.assertIn("新标题", updated)
        self.assertNotIn("开发工程师", updated)
        self.assertNotIn("workspace/skills/lint", updated)

    def test_only_opens_public_entry_files(self):
        self.write("workspace/bots/public/SOUL.md", "# 公开标题")
        for name in ("workspace/profile/PREFERENCES.md", "workspace/profile/MEMORY.md", "workspace/bots/public/MEMORY.md",
                     "workspace/bots/public/incidents/a.md",
                     "workspace/bots/.hidden/SOUL.md", "workspace/bots/_template/SOUL.md", "workspace/skills/.hidden/SKILL.md",
                     "workspace/skills/_template/SKILL.md", "local.json"):
            self.write(name, "不应读取")
        opened = []
        original = io.open

        def track(path, *args, **kwargs):
            opened.append(path)
            return original(path, *args, **kwargs)

        with mock.patch.object(io, "open", side_effect=track):
            result = self.listing()
        self.assertEqual([Path(p) for p in opened], [self.root / "workspace/bots/public/SOUL.md"])
        self.assertIn("公开标题", result)

    def test_summaries_are_bounded_and_sensitive_metadata_is_hidden(self):
        self.write("workspace/bots/example/SOUL.md", "# 角色定位：内部 10.0.0.1")
        self.write("workspace/skills/long/SKILL.md", "---\nname: long\ndescription: " + "长" * 500 + "\n---")
        marker = "sample-do-not-echo"
        fake = 'token = "' + marker + '"'
        self.assertNotIn(marker, catalog.brief(fake))
        result = self.listing()
        self.assertNotIn("10.0.0.1", result)
        self.assertIn("已隐藏", result)
        self.assertIn("长", result)
        self.assertNotIn("长" * 100, result)

    def test_never_follows_directory_or_file_links(self):
        private = self.write("private/SOUL.md", "# 私有数据")
        (self.root / "workspace/bots/other").mkdir(parents=True)
        try:
            (self.root / "workspace/bots/alias").symlink_to(private.parent, target_is_directory=True)
            (self.root / "workspace/bots/other/SOUL.md").symlink_to(private)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持创建软链接")
        result = self.listing()
        self.assertNotIn("私有数据", result)
        self.assertNotIn("workspace/bots/alias", result)
        self.assertNotIn("workspace/bots/other", result)

    def test_root_data_is_not_mixed_with_workspace(self):
        self.write("bots/old/SOUL.md", "# 旧专家")
        self.write("workspace/bots/new/SOUL.md", "# 新专家")
        self.write("profile/MEMORY.md", "- [2026-11-01] 旧记录")
        self.assertNotIn("旧专家", self.listing())
        self.assertIn("新专家", self.listing())
        self.assertFalse(list(catalog.profile_files(self.root)))

    def test_missing_workspace_does_not_replace_index_with_empty_listing(self):
        previous = catalog.MARKER + "已有索引\n"
        index = self.write("INDEX.md", previous)
        with mock.patch.object(catalog, "REPO_DIR", self.root), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(catalog.main(["--write"]), 1)
        self.assertEqual(index.read_text(encoding="utf-8"), previous)

    def test_never_reads_or_writes_through_workspace_link(self):
        private = self.write("elsewhere/profile/MEMORY.md", "- [2026-11-01] 私有记录")
        self.write("elsewhere/bots/hidden/SOUL.md", "# 私有数据")
        try:
            (self.root / "workspace").symlink_to(private.parent.parent, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持创建软链接")
        with mock.patch.object(catalog, "REPO_DIR", self.root), contextlib.redirect_stderr(io.StringIO()):
            for args in ([], ["--write"], ["--search", "私有", "--profile"]):
                self.assertEqual(catalog.main(args), 1)
        self.assertFalse((self.root / "INDEX.md").exists())
        self.assertFalse((private.parent / "INDEX.md").exists())
