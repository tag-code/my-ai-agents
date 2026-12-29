"""只在成功修改档案或完成同步后刷新派生索引。"""
import contextlib
import io
import os
from pathlib import Path
import shutil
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
import _common
import catalog
import link_skills
import new_bot
import sync


class TestRefreshTriggers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.root = home / "repo"
        (self.root / "workspace").mkdir(parents=True)
        self.target = home / "agent" / "skills"
        self.target.mkdir(parents=True)
        registry = self.root / "workspace/agents.json"
        registry.write_text('{"agents":{"test":{"skills_dir":"~/agent/skills"}}}', encoding="utf-8")
        skills = self.root / "workspace/skills"
        bots = self.root / "workspace/bots"
        tpl = self.root / "system/bots/_template"
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}))
        stack.enter_context(mock.patch.multiple(_common, AGENTS_FILE=registry, SKILLS_DIR=skills,
                                               LOCAL_FILE=self.root / "local.json"))
        stack.enter_context(mock.patch.object(link_skills, "SKILLS_DIR", skills))
        stack.enter_context(mock.patch.multiple(new_bot, BOTS_DIR=bots, REPO_DIR=home,
                                               TEMPLATE=tpl))
        stack.enter_context(mock.patch.object(sync, "REPO_DIR", self.root))
        stack.enter_context(mock.patch.object(catalog, "REPO_DIR", home))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        refresh = catalog.refresh_index

        def refresh_temp_repo(root):
            self.assertEqual(root, self.root)
            refresh(root)

        self.refresh = stack.enter_context(mock.patch.object(catalog, "refresh_index",
                                                           side_effect=refresh_temp_repo))

    def test_create_uses_actual_bot_root_and_duplicate_does_not_refresh(self):
        shutil.copytree(ROOT / "system/bots/_template", self.root / "system/bots/_template")
        with mock.patch.object(sys, "argv", ["new_bot.py", "author"]):
            self.assertEqual(new_bot.main(), 0)
            self.assertTrue((self.root / "workspace/bots/author/SOUL.md").is_file())
            self.refresh.assert_called_once_with(self.root)
            self.assertTrue((self.root / "INDEX.md").is_file())
            self.assertIn("workspace/bots/author/SOUL.md", (self.root / "INDEX.md").read_text(encoding="utf-8"))
            self.refresh.reset_mock()
            with self.assertRaises(SystemExit):
                new_bot.main()
            self.refresh.assert_not_called()

    def test_create_rejects_template_link_before_copying_personal_files(self):
        template = self.root / "system/bots/_template"
        shutil.copytree(ROOT / "system/bots/_template", template)
        private = self.root / "workspace/profile/MEMORY.md"
        private.parent.mkdir(parents=True)
        private.write_text("private note\n", encoding="utf-8")
        try:
            (template / "permissions/dev/notes.md").symlink_to(private)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持文件软链接")
        with mock.patch.object(sys, "argv", ["new_bot.py", "author", "--risk", "dev"]):
            with self.assertRaises(SystemExit):
                new_bot.main()
        self.assertFalse((self.root / "workspace/bots/author").exists())
        self.assertEqual(private.read_text(encoding="utf-8"), "private note\n")

    def link(self, *args):
        return link_skills.main(["--agents-none", "--dir", str(self.target), *args])

    def test_only_successful_adoption_refreshes_the_skill_root(self):
        source = self.target / "demo"
        source.mkdir()
        (source / "SKILL.md").write_text(directions.SKILL_TEXT, encoding="utf-8")
        self.assertEqual(self.link("--adopt", "demo", "--list"), 0)
        self.assertEqual(self.link("--adopt", "demo", "--dry-run"), 0)
        self.assertNotEqual(self.link("--adopt", "missing"), 0)
        with mock.patch.object(sys, "stdin") as stdin, mock.patch.object(sys.stdout, "isatty", return_value=True), \
                mock.patch.object(link_skills, "interactive_select_adopt", return_value=[]):
            stdin.isatty.return_value = True
            self.assertEqual(self.link("--adopt"), 0)
        self.refresh.assert_not_called()
        self.assertEqual(self.link("--adopt", "demo"), 0)
        self.refresh.assert_called_once_with(self.root)
        self.assertTrue((self.root / "INDEX.md").is_file())
        self.assertIn("workspace/skills/demo/SKILL.md", (self.root / "INDEX.md").read_text(encoding="utf-8"))
        self.refresh.reset_mock()
        self.assertEqual(self.link("--adopt", "demo"), 0)
        self.assertEqual(self.link("--unlink"), 0)
        self.assertEqual(self.link(), 0)
        self.refresh.assert_not_called()

    def test_sync_success_only_uses_actual_repo(self):
        with mock.patch.object(sync, "resolve", return_value=""), \
                mock.patch.object(sync, "names", return_value=set()), \
                mock.patch.object(sync, "git_path", return_value=self.root / "unused"), \
                mock.patch.object(sync, "preview"), \
                mock.patch.object(sync, "sync_direction", return_value=0) as perform:
            for args in (["--pull"], ["--push"], ["--both"]):
                self.refresh.reset_mock()
                with mock.patch.object(sys, "argv", ["sync.py", *args, "--dry-run"]):
                    self.assertEqual(sync.main(), 0)
                self.refresh.assert_not_called()
                with mock.patch.object(sys, "argv", ["sync.py", *args]):
                    self.assertEqual(sync.main(), 0)
                self.refresh.assert_called_once_with(self.root)
            self.refresh.reset_mock()
            perform.side_effect = sync.SyncError("conflict")
            with mock.patch.object(sys, "argv", ["sync.py", "--both"]):
                self.assertNotEqual(sync.main(), 0)
            self.refresh.assert_not_called()


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class TestIndexAfterSync(unittest.TestCase):
    setUp = directions.DirectionTest.setUp
    git = directions.DirectionTest.git
    write = directions.DirectionTest.write
    sync = directions.DirectionTest.sync
    publish = directions.DirectionTest.publish

    def test_sync_creates_missing_local_index_and_recovers_after_deletion(self):
        shutil.copyfile(ROOT / ".gitignore", self.home / ".gitignore")
        index = self.home / "INDEX.md"
        self.publish(**{directions.BOT: "- [2026-12-23][测试][已验证] Redis timeout\n"})
        self.sync("--pull", "--dry-run")
        self.assertFalse(index.exists())
        self.sync("--pull")
        self.assertTrue(index.is_file())
        self.assertIn("Redis timeout", index.read_text(encoding="utf-8"))
        self.assertEqual(self.git(self.home, "check-ignore", "INDEX.md"), "INDEX.md")
        current = index.read_bytes()
        index.unlink()
        self.sync("--both")
        self.assertEqual(index.read_bytes(), current)
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "INDEX.md"), "")

    def test_index_tracks_local_result_without_staging_or_uploading_it(self):
        index = self.home / "INDEX.md"
        with mock.patch.object(catalog, "REPO_DIR", self.home), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(catalog.main(["--write"]), 0)
        old = index.read_bytes()
        skill = "workspace/skills/fresh-arrival/SKILL.md"
        self.publish(**{skill: directions.SKILL_TEXT.replace("demo", "fresh-arrival")})
        self.sync("--pull", "--scope", "skills", "--dry-run")
        self.assertEqual(index.read_bytes(), old)
        self.sync("--pull", "--scope", "skills")
        self.assertIn("fresh-arrival", index.read_text(encoding="utf-8"))
        (self.home / skill).unlink()
        (self.home / skill).parent.rmdir()
        self.sync("--push", "--scope", "skills")
        self.assertNotIn("fresh-arrival", index.read_text(encoding="utf-8"))
        self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "INDEX.md"), "")

    def test_generated_index_does_not_block_sync_of_divergent_commits(self):
        # 模拟两台设备已有同一份入库的初始索引。后续重建会留下本地差异。
        with mock.patch.object(catalog, "REPO_DIR", self.home), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(catalog.main(["--write"]), 0)
        self.git(self.home, "add", "INDEX.md")
        self.git(self.home, "commit", "-qm", "initial index")
        self.git(self.home, "push", "-q")
        self.git(self.office, "pull", "--ff-only", "-q")
        self.write(self.home, directions.BOT, "- [2026-12-23][测试][已验证] Redis timeout\n")
        self.git(self.home, "commit", "-qam", "local record")
        catalog.refresh_index(self.home)
        self.assertEqual(self.git(self.home, "diff", "--name-only"), "INDEX.md")
        self.publish(**{directions.SKILL: directions.SKILL_TEXT + "cloud\n"})
        self.sync("--both")
        self.assertIn("Redis timeout", self.git(self.cloud, "show", "HEAD:" + directions.BOT))
        self.assertNotIn("Redis timeout", self.git(self.cloud, "show", "HEAD:INDEX.md"))
        self.assertIn("Redis timeout", (self.home / "INDEX.md").read_text(encoding="utf-8"))
        self.assertEqual(self.git(self.home, "diff", "--name-only"), "INDEX.md")
