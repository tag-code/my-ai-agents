"""仅用临时克隆和本地裸仓库验证使用仓上传时的目录保护。"""
from __future__ import annotations

import shutil
import unittest

if __package__:
    from . import test_sync_directions as directions
else:
    import test_sync_directions as directions


DOC = "docs/guide.md"
SCRIPT = "scripts/helper.py"
TEMPLATE = "templates/nested/report layout.md"
UNTRACKED = "docs/local-notes.md"


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class SyncProtectionTest(unittest.TestCase):
    setUp = directions.DirectionTest.setUp
    git = directions.DirectionTest.git
    write = directions.DirectionTest.write
    sync = directions.DirectionTest.sync
    publish = directions.DirectionTest.publish

    def test_missing_direction_never_stages_commits_pushes_or_restores(self):
        before = self.git(self.home, "rev-parse", "HEAD")
        self.write(self.home, directions.BOT, "draft\n")
        self.write(self.home, DOC, "draft guide\n")
        for args in ((), ("-m", "draft"), ("-n",), ("--scope", "bots")):
            with self.subTest(args=args):
                output = self.sync(*args, success=False)
                for flag in ("--pull", "--push", "--both"):
                    self.assertIn(flag, output)
                self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), before)
                self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), before)
                self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "")
                self.assertEqual((self.home / DOC).read_text(), "draft guide\n")

    def test_missing_local_workspace_cannot_publish_mass_deletion(self):
        before = self.git(self.cloud, "rev-parse", "HEAD")
        (self.home / "workspace").rename(self.home.parent / "local-archive")
        self.assertIn("workspace", self.sync("--push", "--scope", "bots", success=False))
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), before)

    def test_missing_remote_workspace_cannot_remove_local_archives(self):
        (self.office / "workspace").rename(self.office.parent / "office-archive")
        self.publish()
        before = self.git(self.home, "rev-parse", "HEAD")
        self.assertIn("workspace", self.sync("--pull", success=False))
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), before)
        self.assertEqual((self.home / directions.BOT).read_text(), "base\n")

    def test_example_updates_keep_personal_preferences_experts_and_skills(self):
        personal = {"workspace/profile/PREFERENCES.md": "my preferences\n",
                    "workspace/bots/ops-expert/MEMORY.md": "my incidents\n",
                    "workspace/skills/my-skill/SKILL.md": "my instructions\n"}
        for path, content in personal.items():
            self.write(self.home, path, content)
        example = "workspace/bots/example-ops-expert/MEMORY.md"
        builtin = "workspace/skills/manage-agents/SKILL.md"
        self.publish(**{example: "example\n", builtin: "new version\n",
                        "workspace/example-profile/PREFERENCES.md": "blank template\n"})
        self.sync("--pull")
        self.assertEqual((self.home / example).read_text(), "example\n")
        self.assertEqual((self.home / builtin).read_text(), "new version\n")
        for path, content in personal.items():
            self.assertEqual((self.home / path).read_text(), content)

    def test_personal_conflicts_stop_the_entire_download(self):
        paths = ("workspace/profile/PREFERENCES.md", directions.BOT, directions.SKILL)
        self.publish(**{**dict.fromkeys(paths, "other version\n"), DOC: "new guide\n"})
        for path in paths:
            self.write(self.home, path, "my version\n")
        for mode in ("--pull", "--both"):
            output = self.sync(mode, success=False)
            for path in paths:
                self.assertIn(path, output)
                self.assertEqual((self.home / path).read_text(), "my version\n")
            self.assertEqual((self.home / DOC).read_text(), "guide\n")

    def test_all_does_not_replace_a_personal_expert_or_skill_with_examples(self):
        self.publish(**{directions.BOT: None, "workspace/bots/demo/SOUL.md": None,
                        "workspace/bots/demo/incidents/.gitkeep": None, directions.SKILL: None,
                        "workspace/bots/example-demo/MEMORY.md": "example\n",
                        "workspace/skills/example-demo/SKILL.md": "example\n"})
        self.git(self.home, "fetch", "-q")
        for args in (("--pull", "-n"), ("--pull", "--scope", "all"), ("--both",)):
            output = self.sync(*args, success=False)
            for path in ("workspace/bots/demo", "workspace/skills/demo"):
                self.assertIn(path, output)
            self.assertEqual((self.home / directions.BOT).read_text(), "base\n")
            self.assertEqual((self.home / directions.SKILL).read_text(), directions.SKILL_TEXT)

    def test_missing_expert_or_skill_cannot_be_published_by_all(self):
        for folder in ("workspace/bots/demo", "workspace/skills/demo"):
            (self.home / folder).rename(self.home.parent / folder.split("/")[1])
        before = self.git(self.cloud, "rev-parse", "HEAD")
        for args in (("--push", "-n"), ("--both",), ("--push",)):
            output = self.sync(*args, success=False)
            self.assertIn("workspace/bots/demo", output)
            self.assertIn("workspace/skills/demo", output)
            self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), before)

    def test_preview_warns_without_restoring_or_staging(self):
        self.write(self.home, DOC, "private staged version\n")
        self.git(self.home, "add", DOC)
        self.write(self.home, DOC, "private worktree version\n")
        self.write(self.home, directions.BOT, "ready\n")
        head = self.git(self.home, "rev-parse", "HEAD")
        for args in (("--push", "--scope", "bots"), ("--both",)):
            with self.subTest(args=args):
                out = self.sync(*args, "-n")
                self.assertIn(DOC, out)
                self.assertIn(directions.BOT, out)
                self.assertNotIn("private ", out)
                self.assertEqual(self.git(self.home, "show", ":" + DOC), "private staged version")
                self.assertEqual((self.home / DOC).read_text(), "private worktree version\n")
                self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), DOC)
                self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), head)
                self.assertFalse((self.home / ".git/my-ai-agents-backups").exists())

    def test_both_restores_tracked_paths_and_preserves_unrelated_staging(self):
        self.write(self.home, SCRIPT, "original script\n")
        self.write(self.home, TEMPLATE, "original template\n")
        self.git(self.home, "add", SCRIPT, TEMPLATE)
        self.git(self.home, "commit", "-qm", "base files")
        self.git(self.home, "push", "-q")
        (self.home / SCRIPT).write_bytes(b"private script\0\xff")
        self.write(self.home, DOC, "private staged version\n")
        self.write(self.home, "README.md", "unrelated\n")
        self.git(self.home, "add", DOC, "README.md")
        self.write(self.home, DOC, "private worktree version\n")
        (self.home / TEMPLATE).unlink()
        self.write(self.home, UNTRACKED, "private notes\n")
        self.write(self.home, directions.BOT, "ready\n")
        out = self.sync("--both", "--scope", "all")
        for path, expected in ((SCRIPT, "original script"), (DOC, "guide"), (TEMPLATE, "original template")):
            self.assertIn(path, out)
            self.assertEqual((self.home / path).read_text(), expected + "\n")
            self.assertEqual(self.git(self.cloud, "show", "HEAD:" + path), expected)
        self.assertNotIn("private ", out)
        self.assertEqual((self.home / UNTRACKED).read_text(), "private notes\n")
        self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "README.md")
        self.assertEqual(self.git(self.cloud, "diff", "--name-only", "HEAD^", "HEAD"), directions.BOT)

        # 备份能分别还原暂存区与工作区，且不含其他档案或未跟踪文件。
        backups = list((self.home / ".git/my-ai-agents-backups").iterdir())
        self.assertEqual(len(backups), 1)
        staged, worktree = backups[0] / "staged.patch", backups[0] / "worktree.patch"
        patches = staged.read_bytes() + worktree.read_bytes()
        for path in ("README.md", directions.BOT, UNTRACKED):
            self.assertNotIn(path.encode(), patches)
        self.git(self.home, "apply", "--index", str(staged))
        self.git(self.home, "apply", str(worktree))
        self.assertEqual(self.git(self.home, "show", ":" + DOC), "private staged version")
        self.assertEqual((self.home / DOC).read_text(), "private worktree version\n")
        self.assertEqual((self.home / SCRIPT).read_bytes(), b"private script\0\xff")
        self.assertFalse((self.home / TEMPLATE).exists())

    def test_backup_failure_keeps_edits_and_stops_upload(self):
        before = self.git(self.cloud, "rev-parse", "HEAD")
        self.write(self.home, ".git/my-ai-agents-backups", "occupied\n")
        self.write(self.home, DOC, "staged\n")
        self.git(self.home, "add", DOC)
        self.write(self.home, DOC, "worktree\n")
        self.write(self.home, directions.BOT, "ready\n")
        self.sync("--push", success=False)
        self.assertEqual(self.git(self.home, "show", ":" + DOC), "staged")
        self.assertEqual((self.home / DOC).read_text(), "worktree\n")
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), before)
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), before)

    def test_staged_deletion_cannot_overwrite_untracked_replacement(self):
        before = self.git(self.cloud, "rev-parse", "HEAD")
        self.git(self.home, "rm", "-q", DOC)
        self.write(self.home, DOC, "local replacement\n")
        self.write(self.home, directions.BOT, "ready\n")
        self.assertIn(DOC, self.sync("--push", success=False))
        self.assertEqual((self.home / DOC).read_text(), "local replacement\n")
        self.assertEqual(self.git(self.home, "ls-files", DOC), "")
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), before)

    def test_new_files_keep_their_worktree_contents_and_are_not_uploaded(self):
        self.write(self.home, UNTRACKED, "only intent\n")
        self.git(self.home, "add", "-N", UNTRACKED)
        self.write(self.home, TEMPLATE, "staged template\n")
        self.git(self.home, "add", TEMPLATE)
        self.write(self.home, TEMPLATE, "revised template\n")
        self.write(self.home, directions.BOT, "ready\n")
        self.sync("--both")
        self.assertEqual((self.home / UNTRACKED).read_text(), "only intent\n")
        self.assertEqual((self.home / TEMPLATE).read_text(), "revised template\n")
        self.assertEqual(self.git(self.home, "ls-files", UNTRACKED, TEMPLATE), "")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", UNTRACKED, TEMPLATE), "")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + directions.BOT), "ready")

    def test_parent_replaced_by_untracked_file_stops_restore(self):
        (self.home / DOC).unlink()
        (self.home / "docs").rmdir()
        self.write(self.home, "docs", "local file in place of folder\n")
        self.sync("--push", success=False)
        self.assertEqual((self.home / "docs").read_text(), "local file in place of folder\n")

    def test_partial_download_survives_upload_and_further_edits_are_flagged(self):
        self.publish(**{DOC: "from office\n", "README.md": "outside scope\n"})
        self.sync("--pull")
        self.write(self.home, directions.BOT, "ready\n")
        self.sync("--both")
        self.assertEqual((self.home / DOC).read_text(), "from office\n")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + directions.BOT), "ready")
        self.write(self.home, DOC, "revised locally\n")
        self.assertIn(DOC, self.sync("--push", success=False))
        self.assertEqual((self.home / DOC).read_text(), "revised locally\n")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + DOC), "from office")

    def test_scoped_uploads_also_protect_excluded_directories(self):
        for i, args in enumerate((("--push",), ("--push", "--scope", "bots"))):
            with self.subTest(args=args):
                self.write(self.home, DOC, "mistake\n")
                self.write(self.home, UNTRACKED, "new draft\n")
                self.git(self.home, "add", UNTRACKED)
                self.write(self.home, directions.BOT, f"ready {i}\n")
                self.assertIn(DOC, self.sync(*args))
                self.assertEqual((self.home / DOC).read_text(), "guide\n")
                self.assertEqual((self.home / UNTRACKED).read_text(), "new draft\n")
                self.assertEqual(self.git(self.home, "ls-files", UNTRACKED), "")
                self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", UNTRACKED), "")
                self.assertEqual(self.git(self.cloud, "show", "HEAD:" + DOC), "guide")
                self.assertEqual(self.git(self.cloud, "show", "HEAD:" + directions.BOT), f"ready {i}")

    def test_protected_history_is_blocked_even_after_revert(self):
        before = self.git(self.cloud, "rev-parse", "HEAD")
        for value in ("mistake", "guide"):
            self.write(self.home, DOC, value + "\n")
            self.git(self.home, "commit", "-qam", "local change")
        head = self.git(self.home, "rev-parse", "HEAD")
        for args in (("--push",), ("--both", "--scope", "all,profile")):
            with self.subTest(args=args):
                self.assertIn(DOC, self.sync(*args, success=False))
                self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), before)
                self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), head)

    def test_push_target_behind_download_source_cannot_receive_protected_history(self):
        target = self.home.parent / "behind.git"
        self.git(self.home, "clone", "--bare", "-q", str(self.cloud), str(target))
        before = self.git(target, "rev-parse", "HEAD")
        self.publish(**{DOC: "upgraded\n"})
        self.sync("--pull")
        self.git(self.home, "remote", "set-url", "--push", "origin", str(target))
        self.write(self.home, directions.BOT, "new\n")
        self.assertIn("推送目标", self.sync("--push", success=False))
        self.assertEqual(self.git(target, "rev-parse", "HEAD"), before)

    def test_pull_does_not_restore_unrelated_local_edits(self):
        self.publish(**{directions.BOT: "from cloud\n"})
        self.write(self.home, DOC, "local work\n")
        self.sync("--pull")
        self.assertEqual((self.home / DOC).read_text(), "local work\n")
        self.assertEqual((self.home / directions.BOT).read_text(), "from cloud\n")

    def test_both_can_receive_updates_after_restoring_local_doc(self):
        self.publish(**{DOC: "cloud update\n"})
        self.write(self.home, DOC, "local change\n")
        self.write(self.home, directions.BOT, "ready\n")
        self.sync("--both")
        self.assertEqual((self.home / DOC).read_text(), "cloud update\n")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + DOC), "cloud update")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + directions.BOT), "ready")
        self.assertEqual(self.git(self.cloud, "diff", "--name-only", "HEAD^", "HEAD"), directions.BOT)
