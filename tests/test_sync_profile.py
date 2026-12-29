"""默认同步个人档案，限制范围时按所选类别同步。所有仓库、HOME 与 Git 远端均位于临时目录。"""
from __future__ import annotations

import shutil
import subprocess
import sys
import unittest

if __package__:
    from . import test_sync_directions as directions
else:
    import test_sync_directions as directions


PREFS = "workspace/profile/PREFERENCES.md"
MEMORY = "workspace/profile/MEMORY.md"
NOTES = "workspace/profile/local-notes.md"
FORMAT = "workspace/profile/preferences/交付格式.md"
GOALS = "workspace/profile/memory/long-term.md"


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class ProfileSyncTest(unittest.TestCase):
    # 复用两个临时克隆和仅允许 file 协议的测试环境，避免重复运行方向测试。
    setUp = directions.DirectionTest.setUp
    git = directions.DirectionTest.git
    write = directions.DirectionTest.write
    sync = directions.DirectionTest.sync
    publish = directions.DirectionTest.publish

    def test_explicit_profile_does_not_include_other_files_or_run_expert_checks(self):
        self.write(self.home, PREFS, "local preferences\n")
        self.write(self.home, MEMORY, "personal memory\n")
        self.write(self.home, NOTES, "keep private\n")
        self.write(self.home, directions.SKILL, "unfinished skill\n")
        self.write(self.home, directions.BOT, "- [draft]\n")
        preview = self.sync("--push", "--scope", "profile", "-n")
        self.assertIn(PREFS, preview)
        self.assertNotIn(NOTES, preview)
        output = self.sync("--push", "--scope", "profile")
        self.assertNotIn("personal memory", preview + output)
        self.assertNotIn("local preferences", preview + output)
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + PREFS), "local preferences")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + MEMORY), "personal memory")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", NOTES), "")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + directions.BOT), "base")

    def test_default_push_and_pull_transfer_profile_between_computers(self):
        files = {PREFS: "my preferences\n", MEMORY: "my memory\n", FORMAT: "my format\n", GOALS: "my goals\n"}
        for path, content in files.items():
            self.write(self.home, path, content)
        self.git(self.home, "add", PREFS)
        preview = self.sync("--push", "-n")
        for path in files:
            self.assertIn(path, preview)
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/profile"), "")
        output = self.sync("--push")

        # 第二台电脑使用同一使用仓的另一份克隆，独立生成个人索引。
        shutil.copytree(self.home / "scripts", self.office / "scripts")
        self.home = self.office
        output += self.sync("--pull")
        for path, content in files.items():
            self.assertEqual((self.home / path).read_text(encoding="utf-8"), content)
            self.assertNotIn(content.strip(), preview + output)
        index = "workspace/profile/INDEX.md"
        self.assertIn("long-term.md", (self.home / index).read_text(encoding="utf-8"))
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", index), "")

    def test_all_combines_local_and_remote_profile_changes(self):
        self.publish(**{GOALS: "office goals\n", directions.BOT: "office update\n"})
        self.write(self.home, PREFS, "home preferences\n")
        self.sync("--both", "--scope", "all")
        self.assertEqual((self.home / GOALS).read_text(), "office goals\n")
        self.assertEqual((self.home / directions.BOT).read_text(), "office update\n")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + PREFS), "home preferences")

    def test_sync_never_transfers_or_adopts_example_profile(self):
        local = "system/profile/PREFERENCES.md"
        remote = "system/profile/memory/long-term.md"
        self.write(self.home, local, "local example\n")
        self.publish(**{remote: "remote example\n"})
        self.sync("--both", "--scope", "profile")
        self.assertFalse((self.home / remote).exists())
        self.assertFalse((self.home / "workspace/profile").exists())
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", local, "workspace/profile"), "")
        self.sync("--both", "--scope", "all")
        self.assertFalse((self.home / "workspace/profile").exists())
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", local, "workspace/profile"), "")

    def test_scoped_expert_and_skill_sync_never_uploads_uncommitted_profile(self):
        self.write(self.home, PREFS, "local preferences\n")
        self.write(self.home, GOALS, "local goals\n")
        self.git(self.home, "add", PREFS)
        for i, args in enumerate((("--push", "--scope", "bots"), ("--both", "--scope", "bots,skills"))):
            self.write(self.home, directions.BOT, "local %s\n" % i)
            self.assertNotIn(PREFS, self.sync(*args, "-n"))
            self.sync(*args)
            self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/profile"), "")
            self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), PREFS)

    def test_topics_use_exact_file_scope_in_preview_upload_and_deletion(self):
        for path in (FORMAT, GOALS, "workspace/profile/INDEX.md", "workspace/profile/preferences/_template.md",
                     "workspace/profile/memory/.draft.md", "workspace/profile/memory/template.md", "workspace/profile/memory/other.txt",
                     "workspace/profile/memory/nested/other.md"):
            self.write(self.home, path, "private data\n")
        preview = self.sync("--push", "--scope", "profile", "-n")
        for path in (FORMAT, GOALS):
            self.assertIn(path, preview)
        self.assertNotIn("private data", preview + self.sync("--push", "--scope", "profile"))
        self.assertEqual(self.git(self.cloud, "-c", "core.quotepath=off", "ls-tree", "-r", "--name-only",
                                  "HEAD", "workspace/profile").splitlines(), [GOALS, FORMAT])
        self.git(self.home, "rm", "-q", FORMAT)
        (self.home / GOALS).unlink()
        self.sync("--push", "--scope", "profile")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/profile"), "")

    def test_mixed_topic_download_and_partial_publish(self):
        other = "workspace/profile/preferences/drafts/another.md"
        self.publish(**{FORMAT: "from office\n", other: "external\n", "workspace/profile/INDEX.md": "remote index\n"})
        self.sync("--pull", "--scope", "bots,skills")
        self.assertFalse((self.home / FORMAT).exists())
        self.assertIn(FORMAT, self.sync("--pull", "--scope", "profile", "-n"))
        self.write(self.home, GOALS, "from home\n")
        self.sync("--both", "--scope", "profile")
        self.assertEqual((self.home / FORMAT).read_text(), "from office\n")
        self.assertFalse((self.home / other).exists())
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + GOALS), "from home")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:workspace/profile/INDEX.md"), "remote index")

    def test_matching_topic_directory_is_never_expanded_by_git(self):
        nested = GOALS + "/notes.md"
        self.write(self.home, nested, "unrelated\n")
        self.publish(**{GOALS: "from office\n"})
        self.sync("--both", "--scope", "profile", success=False)
        self.assertEqual((self.home / nested).read_text(), "unrelated\n")
        self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + GOALS), "from office")

    def test_both_sides_deleted_a_topic_only_in_partial_baseline(self):
        self.publish(**{FORMAT: "from office\n", directions.BOT: "updated\n"})
        self.sync("--pull", "--scope", "profile")
        (self.home / FORMAT).unlink()
        self.publish(**{FORMAT: None})
        self.sync("--pull", "--scope", "all,profile")
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), self.git(self.home, "rev-parse", "HEAD"))

    def test_generated_profile_index_does_not_block_divergent_topic_sync(self):
        def rebuild():
            subprocess.check_output([sys.executable, "scripts/catalog.py", "--write"], cwd=str(self.home), env=self.env)

        self.write(self.home, GOALS, "# 目标\n")
        rebuild()
        self.git(self.home, "add", GOALS, "workspace/profile/INDEX.md", "INDEX.md")
        self.git(self.home, "commit", "-qm", "initial index")
        self.git(self.home, "push", "-q")
        self.git(self.office, "pull", "--ff-only", "-q")
        self.write(self.home, GOALS, "# 目标\n- [2026-12-25] 主题 — 内容\n")
        self.git(self.home, "commit", "-qam", "local topic")
        rebuild()
        self.assertEqual(self.git(self.home, "diff", "--name-only"), "workspace/profile/INDEX.md")
        self.publish(**{FORMAT: "from office\n"})
        self.sync("--both", "--scope", "profile")
        self.assertIn(FORMAT.split("/")[-1], (self.home / "workspace/profile/INDEX.md").read_text(encoding="utf-8"))
        self.assertNotIn(FORMAT.split("/")[-1], self.git(self.cloud, "show", "HEAD:workspace/profile/INDEX.md"))

    def test_topics_check_both_local_and_remote_secrets_before_writing(self):
        marker = "fake" + "Sensitive" + "Marker"
        line = "password" + " = " + marker + "\n"
        self.write(self.home, GOALS, line)
        output = self.sync("--push", "--scope", "profile", success=False)
        self.assertIn("密钥", output)
        self.assertNotIn(marker, output)
        self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "")
        (self.home / GOALS).unlink()
        self.publish(**{FORMAT: line})
        output = self.sync("--pull", "--scope", "profile", success=False)
        self.assertIn("密钥", output)
        self.assertNotIn(marker, output)
        self.assertFalse((self.home / FORMAT).exists())

    def test_topic_directory_and_topic_file_links_are_rejected(self):
        root = self.home / "workspace/profile"
        root.mkdir()
        folder = root / "memory"
        try:
            folder.symlink_to(self.home / "docs", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持创建软链接")
        self.assertIn("个人档案目录", self.sync("--push", "--scope", "profile", success=False))
        folder.unlink()
        target = self.git(self.office, "rev-parse", "HEAD:README.md")
        self.git(self.office, "update-index", "--add", "--cacheinfo", "120000," + target + "," + GOALS)
        self.git(self.office, "commit", "-qm", "topic link")
        self.git(self.office, "push", "-q")
        self.assertIn("普通文件", self.sync("--pull", "--scope", "profile", success=False))
        self.assertFalse((self.home / GOALS).is_symlink())

    def test_scoped_expert_and_skill_sync_rejects_profile_history_even_after_revert(self):
        self.write(self.home, MEMORY, "local\n")
        self.git(self.home, "add", MEMORY)
        self.git(self.home, "commit", "-qm", "private")
        self.git(self.home, "rm", "-q", MEMORY)
        self.git(self.home, "commit", "-qm", "undo")
        old = self.git(self.cloud, "rev-parse", "HEAD")
        for args in (("--push", "--scope", "skills"), ("--both", "--scope", "bots,skills")):
            self.assertIn("范围外", self.sync(*args, success=False))
            self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), old)

    def test_mixed_download_excludes_unrelated_files_even_inside_profile(self):
        self.publish(**{directions.BOT: "remote\n", PREFS: "downloaded\n", NOTES: "external\n"})
        self.write(self.home, NOTES, "my notes\n")
        self.sync("--pull")
        self.assertEqual((self.home / directions.BOT).read_text(), "remote\n")
        self.assertEqual((self.home / PREFS).read_text(), "downloaded\n")
        self.assertEqual((self.home / NOTES).read_text(), "my notes\n")
        self.write(self.home, MEMORY, "local\n")
        self.sync("--both")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + MEMORY), "local")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + NOTES), "external")
        self.assertEqual((self.home / NOTES).read_text(), "my notes\n")

    def test_combined_scope_and_staged_profile_deletion(self):
        self.write(self.home, MEMORY, "first\n")
        self.write(self.home, directions.BOT, "local\n")
        self.write(self.home, "docs/guide.md", "other\n")
        self.sync("--both", "--scope", "skills,profile,bots")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + directions.BOT), "local")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:docs/guide.md"), "guide")
        self.git(self.home, "rm", "-q", MEMORY)
        self.assertIn("workspace/profile", self.sync("--push", "--scope", "all,profile", success=False))
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + MEMORY), "first")
        self.sync("--push", "--scope", "profile")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", MEMORY), "")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:docs/guide.md"), "guide")

    def test_secret_in_profile_stops_before_staging_and_hides_original(self):
        marker = "fake" + "Sensitive" + "Marker"
        self.write(self.home, PREFS, "password" + " = " + marker + "\n")
        old = self.git(self.cloud, "rev-parse", "HEAD")
        output = self.sync("--push", "--scope", "profile", success=False)
        self.assertIn("密钥", output)
        self.assertNotIn(marker, output)
        self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "")
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), old)

    def test_explicit_push_without_upstream_to_existing_remote(self):
        self.git(self.home, "branch", "--unset-upstream")
        self.write(self.home, PREFS, "only me\n")
        self.sync("--push", "--scope", "profile")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + PREFS), "only me")
        self.assertEqual(self.git(self.home, "rev-parse", "--abbrev-ref", "@{u}"), "origin/main")

    def test_first_profile_only_push_to_empty_remote(self):
        root = self.home.parent
        empty = root / "empty.git"
        self.git(root, "init", "-q", "--bare", str(empty))
        old = self.home
        self.home = root / "fresh"
        self.home.mkdir()
        shutil.copytree(old / "scripts", self.home / "scripts")
        self.git(self.home, "init", "-q")
        self.git(self.home, "symbolic-ref", "HEAD", "refs/heads/main")
        self.git(self.home, "remote", "add", "origin", str(empty))
        self.write(self.home, MEMORY, "mine\n")
        self.git(self.home, "add", MEMORY)
        self.git(self.home, "commit", "-qm", "archive")
        self.write(self.home, PREFS, "first\n")
        self.assertIn("范围外", self.sync("--push", "--scope", "bots,skills", success=False))
        self.assertEqual(self.git(empty, "branch", "--list"), "")
        self.sync("--push", "--scope", "profile")
        self.assertEqual(self.git(empty, "show", "main:" + PREFS), "first")
        self.assertEqual(self.git(empty, "show", "main:" + MEMORY), "mine")

    def test_remote_secret_does_not_enter_local_files_or_output(self):
        marker = "fake" + "Sensitive" + "Marker"
        self.publish(**{PREFS: "password" + " = " + marker + "\n"})
        output = self.sync("--pull", "--scope", "profile", success=False)
        self.assertNotIn(marker, output)
        self.assertIn("密钥", output)
        self.assertFalse((self.home / PREFS).exists())

    def test_expert_upload_does_not_pull_private_remote_files(self):
        self.publish(**{PREFS: "cloud only\n"})
        self.write(self.home, directions.BOT, "local\n")
        self.sync("--push", "--scope", "bots")
        self.assertFalse((self.home / PREFS).exists())
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + PREFS), "cloud only")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + directions.BOT), "local")

    def test_remote_profile_cannot_be_a_link(self):
        target = self.git(self.office, "rev-parse", "HEAD:README.md")
        self.git(self.office, "update-index", "--add", "--cacheinfo", "120000," + target + ",workspace/profile")
        self.git(self.office, "commit", "-qm", "bad link")
        self.git(self.office, "push", "-q")
        output = self.sync("--pull", "--scope", "profile", success=False)
        self.assertIn("个人档案目录", output)
        self.assertFalse((self.home / "workspace/profile").is_symlink())

    def test_profile_path_cannot_be_a_directory(self):
        self.write(self.home, PREFS + "/secret-note.md", "private\n")
        self.sync("--push", "--scope", "profile", success=False)
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/profile"), "")

    def test_profile_file_scope_excludes_old_commits_below_same_name(self):
        nested = PREFS + "/private.md"
        self.write(self.home, nested, "private\n")
        self.git(self.home, "add", nested)
        self.git(self.home, "commit", "-qm", "nested file")
        self.git(self.home, "rm", "-q", nested)
        self.git(self.home, "commit", "-qm", "remove nested file")
        self.write(self.home, PREFS, "preferences\n")
        self.assertIn("范围外", self.sync("--push", "--scope", "profile", success=False))
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/profile"), "")
