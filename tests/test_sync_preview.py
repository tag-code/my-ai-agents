"""同步预览必须同时说明文件改动和待推送的提交。"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import _common  # noqa: E402
import sync  # noqa: E402


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class TestSyncPreview(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        env = mock.patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                              GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                              GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_EMAIL="test@example.org",
                              GIT_ALLOW_PROTOCOL="file", HOME=str(self.repo), USERPROFILE=str(self.repo))
        env.start()
        self.addCleanup(env.stop)
        self.git("init", "--quiet")
        self.git("symbolic-ref", "HEAD", "refs/heads/preview-test")
        self.git("remote", "add", "origin", str(self.repo / "offline.git"))
        self.bots = self.repo / "workspace/bots"
        self.bots.mkdir(parents=True)
        for version in ("base", "local"):
            (self.bots / "demo.md").write_text(version, encoding="utf-8")
            self.git("add", "workspace/bots")
            self.git("commit", "-qm", version)

    def git(self, *args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=str(self.repo), encoding="utf-8").strip()

    def preview(self) -> str:
        out = io.StringIO()
        with mock.patch.object(_common, "REPO_DIR", self.repo), mock.patch.object(sync, "REPO_DIR", self.repo), \
             mock.patch.object(sys, "argv", ["sync.py", "--push", "-n"]), contextlib.redirect_stdout(out):
            self.assertEqual(sync.main(), 0)
        return out.getvalue()

    def set_ahead(self, branch: str) -> None:
        self.git("update-ref", f"refs/remotes/origin/{branch}", "HEAD^")

    def test_preview_shows_unpushed_commit_when_worktree_is_clean(self) -> None:
        self.set_ahead("other")
        self.git("branch", "--set-upstream-to=origin/other")
        out = self.preview()
        self.assertIn("1 个本地提交待推送", out)
        self.assertEqual(self.git("rev-list", "--count", "@{u}..HEAD"), "1")

    def test_preview_shows_both_changes_and_unpushed_commits_without_tracking(self) -> None:
        self.set_ahead("preview-test")
        (self.bots / "note.md").write_text("new\n", encoding="utf-8")
        out = self.preview()
        self.assertIn("workspace/bots/note.md", out)
        self.assertIn("1 个本地提交待推送", out)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_preview_reports_first_push_without_claiming_known_remote_history(self) -> None:
        out = self.preview()
        self.assertIn("preview-test", out)
        self.assertIn("待推送", out)
        self.assertNotIn("个本地提交待推送", out)

    def test_preview_distinguishes_missing_origin_from_up_to_date_branch(self) -> None:
        self.git("update-ref", "refs/remotes/origin/preview-test", "HEAD")
        self.assertNotIn("待推送", self.preview())
        self.git("remote", "remove", "origin")
        self.assertIn("未配置", self.preview())
