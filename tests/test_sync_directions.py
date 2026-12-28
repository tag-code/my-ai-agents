"""在两个独立的临时克隆间同步。除 file 以外不允许 Git 连接其他协议。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BOT = "workspace/bots/demo/MEMORY.md"
SKILL = "workspace/skills/demo/SKILL.md"
SKILL_TEXT = "---\nname: demo\ndescription: a skill\n---\n"


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class DirectionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home, self.office, self.cloud = root / "home", root / "office", root / "cloud.git"
        self.home.mkdir()
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                        GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_EMAIL="test@example.org",
                        GIT_ALLOW_PROTOCOL="file", HOME=str(root), USERPROFILE=str(root),
                        PYTHONDONTWRITEBYTECODE="1")
        self.git(self.home, "init", "-q")
        self.git(self.home, "symbolic-ref", "HEAD", "refs/heads/main")
        self.write(self.home, BOT, "base\n")
        self.write(self.home, "workspace/bots/demo/SOUL.md", "# demo\n")
        self.write(self.home, "workspace/bots/demo/incidents/.gitkeep", "")
        self.write(self.home, SKILL, SKILL_TEXT)
        self.write(self.home, "docs/guide.md", "guide\n")
        self.write(self.home, "README.md", "README\n")
        self.write(self.home, "workspace/agents.json", '{"agents":{"demo":{"skills_dir":"~/demo-skills"}}}')
        self.write(self.home, ".gitignore", "local.json\n*.log\n")
        self.git(self.home, "add", ".")
        self.git(self.home, "commit", "-qm", "base")
        self.git(root, "clone", "--bare", "-q", str(self.home), str(self.cloud))
        self.git(self.home, "remote", "add", "origin", str(self.cloud))
        self.git(self.home, "fetch", "-q")
        self.git(self.home, "branch", "--set-upstream-to=origin/main")
        self.git(root, "clone", "-q", str(self.cloud), str(self.office))
        shutil.copytree(ROOT / "scripts", self.home / "scripts", ignore=shutil.ignore_patterns("__pycache__"))

    def git(self, cwd, *args):
        return subprocess.check_output(["git", *args], cwd=str(cwd), env=self.env,
                                       encoding="utf-8", stderr=subprocess.STDOUT).strip()

    def write(self, root, path, text):
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")

    def publish(self, **files):
        for path, content in files.items():
            if content is None:
                (self.office / path).unlink()
            else:
                self.write(self.office, path, content)
        self.git(self.office, "add", "-A")
        self.git(self.office, "commit", "-qm", "office")
        self.git(self.office, "push", "-q")

    def sync(self, *args, success=True):
        proc = subprocess.run([sys.executable, "scripts/sync.py", *args], cwd=str(self.home),
                              env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode == 0, success, proc.stdout)
        self.assertNotIn("Traceback", proc.stdout)
        self.assertNotIn("unrecognized arguments", proc.stdout)
        return proc.stdout

    def test_pull_fast_forwards_clean_clone_and_never_uploads(self):
        self.publish(**{BOT: "remote\n"})
        old = self.git(self.cloud, "rev-parse", "HEAD")
        self.sync("--pull")
        self.assertEqual((self.home / BOT).read_text(), "remote\n")
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), old)
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), old)
        self.assertFalse((self.home / "local.json").exists())

    def test_pull_one_category_from_mixed_commit_then_repeat_and_catch_up(self):
        self.publish(**{BOT: "remote\n", SKILL: SKILL_TEXT + "remote\n", "docs/guide.md": "2\n"})
        old = self.git(self.home, "rev-parse", "HEAD")
        self.sync("--pull", "--scope", "bots")
        self.assertEqual((self.home / BOT).read_text(), "remote\n")
        self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT)
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), old)
        self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "")
        self.sync("--pull", "--scope", "bots")
        self.publish(**{BOT: "third\n"})
        self.sync("--pull", "--scope", "bots,skills")
        self.assertEqual((self.home / BOT).read_text(), "third\n")
        self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT + "remote\n")
        self.assertEqual((self.home / "docs/guide.md").read_text(), "guide\n")
        self.sync("--pull")
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), self.git(self.cloud, "rev-parse", "HEAD"))
        self.assertEqual(self.git(self.home, "diff", "--name-only"), "")

    def test_both_with_remote_only_does_not_exit_early(self):
        self.publish(**{BOT: "cloud only\n"})
        self.sync("--both")
        self.assertEqual((self.home / BOT).read_text(), "cloud only\n")
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), self.git(self.cloud, "rev-parse", "HEAD"))

    def test_both_combines_files_without_touching_unrelated_staging(self):
        self.publish(**{SKILL: SKILL_TEXT + "cloud\n"})
        self.write(self.home, BOT, "local\n")
        self.write(self.home, "README.md", "staged\n")
        self.git(self.home, "add", "README.md")
        self.sync("--both", "--scope", "bots,skills", "-m", "two way")
        self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT + "cloud\n")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "local")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:README.md"), "README")
        self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "README.md")
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), self.git(self.cloud, "rev-parse", "HEAD"))

    def test_push_selects_only_experts_and_keeps_unrelated_edits(self):
        self.write(self.home, BOT, "local\n")
        self.write(self.home, SKILL, SKILL_TEXT + "local\n")
        self.git(self.home, "add", SKILL)
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "local")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + SKILL), SKILL_TEXT.strip())
        self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), SKILL)

    def test_push_never_publishes_prior_out_of_scope_commit(self):
        self.write(self.home, "README.md", "private\n")
        self.git(self.home, "commit", "-qam", "local only")
        self.write(self.home, BOT, "local\n")
        old = self.git(self.cloud, "rev-parse", "HEAD")
        self.sync("--push", "--scope", "bots", success=False)
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), old)

    def test_conflicts_stop_without_overwriting_files_or_pushing(self):
        self.publish(**{BOT: "office\n", SKILL: SKILL_TEXT + "cloud\n"})
        self.write(self.home, BOT, "home\n")
        before = self.git(self.cloud, "rev-parse", "HEAD")
        for mode in ("--pull", "--push", "--both"):
            self.sync(mode, success=False)
            self.assertEqual((self.home / BOT).read_text(), "home\n")
            self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT)
            self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), before)

    def test_directional_preview_never_touches_index_files_or_links(self):
        self.write(self.home, BOT, "home\n")
        self.publish(**{SKILL: SKILL_TEXT + "cloud\n"})
        previous = self.git(self.home, "rev-parse", "HEAD")
        self.git(self.home, "fetch", "-q")
        for mode in ("--pull", "--push", "--both"):
            out = self.sync(mode, "-n")
            self.assertIn(SKILL if mode == "--pull" else BOT, out)
            self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), previous)
            self.assertEqual(self.git(self.home, "diff", "--cached", "--name-only"), "")
            self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT)

    def test_pull_reconciles_saved_links_for_added_and_deleted_skills(self):
        dest = self.home.parent / "demo-skills"
        dest.mkdir()
        self.write(self.home, "local.json", json.dumps({"link_skills": {"agents": ["demo"]}}))
        self.sync("--pull", "--scope", "skills")
        self.assertTrue((dest / "demo" / "SKILL.md").is_file())
        self.publish(**{SKILL: None, "workspace/skills/new/SKILL.md": SKILL_TEXT.replace("demo","new")})
        self.sync("--pull", "--scope", "skills")
        self.assertFalse(os.path.lexists(str(dest / "demo")))
        self.assertTrue((dest / "new" / "SKILL.md").is_file())

    def test_push_deletes_last_tracked_skill(self):
        shutil.rmtree(self.home / "workspace/skills")
        self.sync("--push", "--scope", "skills")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/skills"), "")

    def test_push_ignores_unselected_workspace_files(self):
        self.write(self.home, "workspace/notes.md", "local only\n")
        self.write(self.home, BOT, "ready\n")
        self.sync("--push")
        self.assertEqual(self.git(self.cloud, "diff", "--name-only", "HEAD^", "HEAD"), BOT)
        self.assertEqual((self.home / "workspace/notes.md").read_text(), "local only\n")

    def test_push_rejects_history_from_another_workspace_directory(self):
        self.write(self.home, SKILL, SKILL_TEXT + "local\n")
        self.git(self.home, "commit", "-qam", "private skill")
        self.write(self.home, BOT, "ready\n")
        old = self.git(self.cloud, "rev-parse", "HEAD")
        self.assertIn("范围外", self.sync("--push", "--scope", "bots", success=False))
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), old)

    def test_workspace_link_is_rejected(self):
        directory = self.home / "workspace"
        moved = self.home.parent / "outside"
        directory.rename(moved)
        try:
            directory.symlink_to(moved, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持创建软链接")
        for args in (("--push", "-n"), ("--pull", "--scope", "profile"), ("--both",)):
            self.assertIn("workspace", self.sync(*args, success=False))

    def test_remote_workspace_link_is_not_a_deletion(self):
        self.git(self.office, "rm", "-qr", "workspace")
        target = self.git(self.office, "rev-parse", "HEAD:README.md")
        self.git(self.office, "update-index", "--add", "--cacheinfo", "120000," + target + ",workspace")
        self.git(self.office, "commit", "-qm", "bad workspace")
        self.git(self.office, "push", "-q")
        self.assertIn("workspace", self.sync("--pull", success=False))
        self.assertEqual((self.home / BOT).read_text(), "base\n")

    def test_pull_and_both_need_remote(self):
        self.git(self.home, "remote", "remove", "origin")
        self.write(self.home, BOT, "home\n")
        old = self.git(self.home, "rev-parse", "HEAD")
        for mode in ("--pull", "--both"):
            self.sync(mode, success=False)
            self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), old)

    def test_two_committed_changes_can_sync_in_both_directions(self):
        self.publish(**{SKILL: SKILL_TEXT + "cloud\n"})
        self.write(self.home, BOT, "offline\n")
        self.git(self.home, "commit", "-qam", "offline")
        self.sync("--both")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "offline")
        self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT + "cloud\n")
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), self.git(self.cloud, "rev-parse", "HEAD"))

    def test_staged_registry_deletion_is_uploaded(self):
        self.git(self.home, "rm", "-q", "workspace/agents.json")
        self.sync("--push")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", "workspace/agents.json"), "")

    def test_both_in_mixed_history_and_subsequent_local_changes(self):
        self.publish(**{"docs/guide.md": "changed\n", SKILL: SKILL_TEXT + "office\n"})
        self.write(self.home, BOT, "new\n")
        self.sync("--both", "--scope", "bots,skills")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "new")
        self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT + "office\n")
        self.assertEqual((self.home / "docs/guide.md").read_text(), "guide\n")
        self.write(self.home, BOT, "newer\n")
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "newer")
        previous = self.git(self.cloud, "rev-parse", "HEAD")
        self.sync("--both")
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), previous)
        self.assertEqual((self.home / "docs/guide.md").read_text(), "changed\n")
        self.assertEqual(self.git(self.home, "diff", "--name-only"), "")

    def test_push_keeps_worktree_reversal_of_an_older_local_commit(self):
        self.write(self.home, BOT, "unwanted\n")
        self.git(self.home, "commit", "-qam", "older edit")
        self.write(self.home, BOT, "base\n")
        self.sync("--push")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "base")

    def test_no_links_and_expert_only_do_not_install_anything(self):
        self.write(self.home, "local.json", json.dumps({"link_skills": {"agents": ["demo"]}}))
        self.sync("--pull", "--scope", "bots")
        self.sync("--both", "--no-links")
        self.assertFalse((self.home.parent / "demo-skills").exists())

    def test_push_checks_earlier_commits_even_if_later_reverted(self):
        self.write(self.home, "README.md", "temporary\n")
        self.git(self.home, "commit", "-qam", "outsider")
        self.write(self.home, "README.md", "README\n")
        self.git(self.home, "commit", "-qam", "undo")
        old = self.git(self.cloud, "rev-parse", "HEAD")
        self.sync("--both", "--scope", "bots,skills", success=False)
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), old)

    def test_upload_does_not_leak_sensitive_content_from_prior_commits(self):
        marker = "test" + "Sensitive" + "Value"
        self.write(self.home, BOT, "password" + " = " + marker + "\n")
        self.git(self.home, "commit", "-qam", "older")
        self.write(self.home, BOT, "now safe\n")
        self.git(self.home, "commit", "-qam", "corrected")
        old = self.git(self.cloud, "rev-parse", "HEAD")
        out = self.sync("--push", success=False)
        self.assertNotIn(marker, out)
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), old)

    def test_expert_upload_ignores_invalid_unselected_skills(self):
        self.write(self.home, SKILL, "still being drafted\n")
        self.write(self.home, BOT, "ready to share\n")
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "ready to share")
        self.assertEqual((self.home / SKILL).read_text(), "still being drafted\n")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + SKILL), SKILL_TEXT.strip())

    def test_download_never_overwrites_ignored_or_untracked_file(self):
        log = "workspace/bots/demo/notes.log"
        self.write(self.office, log, "tracked on cloud\n")
        self.git(self.office, "add", "-f", log)
        self.publish(**{BOT: "office\n"})
        self.write(self.home, log, "only on this computer\n")
        self.sync("--pull", "--scope", "bots", success=False)
        self.assertEqual((self.home / log).read_text(), "only on this computer\n")
        self.assertEqual((self.home / BOT).read_text(), "base\n")

    def test_divergent_both_stops_before_overwriting_ignored_files(self):
        note = "workspace/bots/demo/notes.md"
        self.write(self.home, ".git/info/exclude", note + "\n")
        self.write(self.home, note, "local only\n")
        self.write(self.home, BOT, "offline work\n")
        self.git(self.home, "commit", "-qam", "offline")
        self.publish(**{note: "remote version\n"})
        local = self.git(self.home, "rev-parse", "HEAD")
        remote = self.git(self.cloud, "rev-parse", "HEAD")
        self.assertIn(note, self.sync("--both", "--scope", "bots", success=False))
        self.assertEqual((self.home / note).read_text(), "local only\n")
        self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), local)
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), remote)

    def test_divergent_both_respects_ignored_file_name_case_on_disk(self):
        local, remote = "workspace/bots/demo/notes.MD", "workspace/bots/demo/notes.md"
        self.write(self.home, ".git/info/exclude", local + "\n")
        self.write(self.home, local, "local only\n")
        if not (self.home / remote).exists():
            self.skipTest("当前文件系统区分文件名大小写")
        self.write(self.home, BOT, "offline work\n")
        self.git(self.home, "commit", "-qam", "offline")
        self.publish(**{remote: "remote version\n"})
        self.assertIn("notes.", self.sync("--both", "--scope", "bots", success=False))
        self.assertEqual((self.home / local).read_text(), "local only\n")

    def test_replaying_intermediate_commits_cannot_delete_ignored_file(self):
        note = "workspace/bots/demo/notes.log"
        self.write(self.home, note, "older version\n")
        self.git(self.home, "add", "-f", note)
        self.git(self.home, "commit", "-qm", "include note")
        self.git(self.home, "rm", "-q", note)
        self.write(self.home, BOT, "offline work\n")
        self.git(self.home, "commit", "-qam", "remove note")
        self.write(self.home, note, "new local version\n")
        self.publish(**{SKILL: SKILL_TEXT + "remote\n"})
        self.assertIn(note, self.sync("--both", "--scope", "bots,skills", success=False))
        self.assertEqual((self.home / note).read_text(), "new local version\n")

    def test_partial_pull_keeps_tracking_ignored_files_until_deleted(self):
        note = "workspace/bots/demo/notes.md"
        self.write(self.home, ".git/info/exclude", note + "\n")
        self.publish(**{note: "remote\n", SKILL: SKILL_TEXT + "other change\n"})
        remote = self.git(self.cloud, "rev-parse", "HEAD")
        self.sync("--pull", "--scope", "bots")
        self.assertEqual((self.home / note).read_text(), "remote\n")
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), remote)

        self.publish(**{note: "updated\n"})
        self.sync("--both", "--scope", "bots")
        self.assertEqual((self.home / note).read_text(), "updated\n")
        self.write(self.home, note, "local edit\n")
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + note), "local edit")
        (self.home / note).unlink()
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", note), "")
        self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT)

    def test_repeated_push_does_not_recreate_a_partially_deleted_path(self):
        registry = "workspace/agents.json"
        self.publish(**{registry: None, "README.md": "outside scope\n"})
        remote = self.git(self.cloud, "rev-parse", "HEAD")
        self.sync("--pull")
        self.assertFalse((self.home / registry).exists())
        self.sync("--push")
        self.assertEqual(self.git(self.cloud, "rev-parse", "HEAD"), remote)
        self.assertEqual((self.home / "README.md").read_text(), "README\n")

    def test_preview_and_push_include_only_explicitly_staged_ignored_files(self):
        note, other = "workspace/bots/demo/notes.log", "workspace/bots/demo/private.log"
        self.write(self.home, note, "for upload\n")
        self.write(self.home, other, "local only\n")
        self.git(self.home, "add", "-f", note)
        preview = self.sync("--push", "--scope", "bots", "-n")
        self.assertIn(note, preview)
        self.assertNotIn(other, preview)
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + note), "for upload")
        self.assertEqual(self.git(self.cloud, "ls-tree", "HEAD", other), "")

    def test_partial_push_keeps_explicitly_staged_ignored_file(self):
        note = "workspace/bots/demo/notes.log"
        self.publish(**{SKILL: SKILL_TEXT + "other change\n"})
        self.write(self.home, ".git/info/exclude", note + "\n")
        self.write(self.home, note, "for upload\n")
        self.git(self.home, "add", "-f", note)
        self.write(self.home, BOT, "also ready\n")
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "diff", "--name-only", "HEAD^", "HEAD").splitlines(), [BOT, note])
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + note), "for upload")
        self.assertEqual((self.home / SKILL).read_text(), SKILL_TEXT)

    def test_partial_sync_handles_remote_revert_then_new_local_version(self):
        self.publish(**{BOT: "second\n", SKILL: SKILL_TEXT + "second\n"})
        self.sync("--pull", "--scope", "bots")
        self.publish(**{BOT: "base\n"})
        self.sync("--pull", "--scope", "bots")
        self.write(self.home, BOT, "new\n")
        self.sync("--push", "--scope", "bots")
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "new")

    def test_partial_transfer_never_executes_unselected_new_hook(self):
        self.git(self.home, "config", "core.hooksPath", ".githooks")
        hook = ".githooks/post-checkout"
        self.write(self.office, hook, "#!/bin/sh\nexit 1\n")
        self.git(self.office, "add", "--chmod=+x", hook)
        self.git(self.office, "commit", "-qm", "unrelated hook")
        self.git(self.office, "push", "-q")
        self.write(self.home, BOT, "published\n")
        self.sync("--push", "--scope", "bots")
        self.assertFalse((self.home / hook).exists())
        self.assertEqual(self.git(self.cloud, "show", "HEAD:" + BOT), "published")
