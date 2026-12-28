"""在临时克隆和本地裸仓库验证整份个人档案丢失时的保护。"""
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
TOPIC = "workspace/profile/memory/goals.md"
PROFILE = "workspace/profile"


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class ProfileGuardTest(unittest.TestCase):
    setUp = directions.DirectionTest.setUp
    git = directions.DirectionTest.git
    write = directions.DirectionTest.write
    sync = directions.DirectionTest.sync
    publish = directions.DirectionTest.publish

    def init_profile(self, success=False):
        target = self.home / "workspace/example-profile"
        if not target.exists():
            shutil.copytree(directions.ROOT / "workspace/example-profile", target)
        proc = subprocess.run([sys.executable, "scripts/catalog.py", "--init-profile"], cwd=str(self.home),
                              env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.assertEqual(proc.returncode == 0, success, proc.stdout)
        if not success:
            self.assertIn("个人档案", proc.stdout)
            self.assertFalse((self.home / PREFS).exists())

    def test_missing_directory_blocks_upload_and_initialization_before_restoring_protected_files(self):
        self.publish(**{PREFS: "office\n", TOPIC: "goals\n"})
        self.sync("--pull")
        shutil.rmtree(self.home / PROFILE)
        self.write(self.home, "docs/guide.md", "keep untouched\n")
        self.init_profile()
        for args in (("--push", "-n"), ("--push",), ("--both",)):
            self.assertIn("workspace/profile", self.sync(*args, success=False))
        self.assertFalse((self.home / PROFILE).exists())
        self.assertEqual((self.home / "docs/guide.md").read_text(), "keep untouched\n")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + PREFS), "office")

    def test_only_generated_index_left_requires_confirmation_but_narrow_scope_is_unaffected(self):
        self.publish(**{TOPIC: "goals\n"})
        self.sync("--pull")
        (self.home / TOPIC).unlink()
        self.assertTrue((self.home / PROFILE / "INDEX.md").exists())
        self.init_profile()
        self.assertIn("workspace/profile", self.sync("--both", "--scope", "all", success=False))
        self.write(self.home, directions.BOT, "new\n")
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + TOPIC), "goals")
        self.sync("--push", "--scope", "profile")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", PROFILE), "")

    def test_partial_baseline_prevents_empty_upload_and_reinitialization(self):
        self.publish(**{TOPIC: "goals\n", "README.md": "unrelated\n"})
        self.sync("--pull", "--scope", "profile")
        self.assertEqual(self.git(self.home, "ls-tree", "HEAD", PROFILE), "")
        shutil.rmtree(self.home / PROFILE)
        self.init_profile()
        self.assertIn("workspace/profile", self.sync("--push", success=False))
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + TOPIC), "goals")

    def test_initializer_checks_staged_files_and_known_remote_before_copying(self):
        self.write(self.home, TOPIC, "draft\n")
        self.git(self.home, "add", TOPIC)
        shutil.rmtree(self.home / PROFILE)
        self.init_profile()
        self.git(self.home, "restore", "--staged", TOPIC)
        self.publish(**{PREFS: "office\n"})
        self.git(self.home, "fetch", "-q")
        self.git(self.home, "branch", "--unset-upstream")
        self.init_profile()

    def test_committed_deletion_is_checked_against_upstream(self):
        self.publish(**{TOPIC: "goals\n"})
        self.sync("--pull")
        shutil.rmtree(self.home / PROFILE)
        self.git(self.home, "commit", "-qam", "remove profile")
        self.init_profile()
        self.assertIn("workspace/profile", self.sync("--both", success=False))
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + TOPIC), "goals")

    def test_staged_deletions_do_not_authorize_clearing_multiple_files(self):
        self.publish(**{PREFS: "office\n", TOPIC: "goals\n"})
        self.sync("--pull")
        self.git(self.home, "rm", "-q", PREFS)
        (self.home / TOPIC).unlink()
        self.assertIn("workspace/profile", self.sync("--push", "-n", success=False))
        self.git(self.home, "add", "-u", TOPIC)
        self.assertIn("workspace/profile", self.sync("--both", success=False))
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + TOPIC), "goals")

    def test_remote_deletion_protects_local_profile_until_confirmed(self):
        self.publish(**{PREFS: "office\n", TOPIC: "goals\n"})
        self.sync("--pull")
        self.publish(**{PREFS: None, TOPIC: None, directions.BOT: "new\n"})
        self.git(self.home, "fetch", "-q")
        for args in (("--pull", "-n"), ("--pull",), ("--both", "--scope", "all")):
            self.assertIn("workspace/profile", self.sync(*args, success=False))
        self.assertEqual((self.home / PREFS).read_text(), "office\n")
        self.assertEqual((self.home / directions.BOT).read_text(), "base\n")
        self.sync("--pull", "--scope", "profile")
        self.assertFalse((self.home / PREFS).exists())

    def test_initial_creation_and_individual_deletion_still_work(self):
        self.init_profile(success=True)
        self.write(self.home, TOPIC, "long-term goals\n")
        self.sync("--push")
        (self.home / TOPIC).unlink()
        self.sync("--both")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", TOPIC), "")
        self.assertTrue(self.git(self.cloud, "ls-tree", "HEAD", PREFS))
