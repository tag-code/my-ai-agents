"""只在临时仓库和用户目录里验证整套安装、预览和卸载。"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("git"), "需要 Git")
class TestUninstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "usage repo"
        self.entry = self.home / "my-ai-agents"
        self.skill = self.home / ".codex/skills/use-bot"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), MY_AI_AGENTS_HOME=str(self.entry),
                        PYTHONDONTWRITEBYTECODE="1", GIT_ALLOW_PROTOCOL="file",
                        GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                        GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_EMAIL="test@example.org")
        for folder in ("scripts", ".githooks", "system/skills/use-bot"):
            shutil.copytree(ROOT / folder, self.repo / folder, ignore=shutil.ignore_patterns("__pycache__"))
        (self.repo / "workspace").mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / "system/agents.json", self.repo / "system")
        shutil.copy2(ROOT / ".gitignore", self.repo)
        self.git("init", "-q")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, encoding="utf-8").strip()

    def bootstrap(self, *args):
        proc = subprocess.run([sys.executable, "scripts/bootstrap.py", *args], cwd=self.repo, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def symlink(self, target):
        try:
            self.entry.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持创建软链接")

    def test_preview_and_repeated_uninstall_preserve_work_and_upstream(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")
        head = self.git("rev-parse", "HEAD")
        origin = (self.home / "cloud.git").as_posix()
        self.git("remote", "add", "origin", origin)
        self.git("update-ref", "refs/remotes/origin/main", head)
        self.git("branch", "--set-upstream-to=origin/main")
        source = self.repo / "system/skills/use-bot/SKILL.md"
        source.write_text("staged", encoding="utf-8")
        self.git("add", source.relative_to(self.repo).as_posix())
        source.write_text("working", encoding="utf-8")
        self.bootstrap("--link-skills", "--agents", "codex", "--save")
        self.bootstrap()
        config = self.git("config", "--local", "--list")
        local = (self.repo / "local.json").read_bytes()
        self.bootstrap("--uninstall", "--dry-run")
        self.assertEqual(self.git("config", "--local", "--list"), config)
        self.assertEqual((self.repo / "local.json").read_bytes(), local)
        self.assertTrue(self.entry.samefile(self.repo))
        self.assertTrue(self.skill.samefile(source.parent))
        for _ in range(2):
            self.bootstrap("--uninstall")
            self.assertFalse(os.path.lexists(self.entry))
            self.assertFalse(os.path.lexists(self.skill))
            self.assertNotIn("core.hookspath=", self.git("config", "--local", "--list").lower())
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(self.git("remote", "get-url", "origin"), origin)
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "@{u}"), "origin/main")
        self.assertEqual(self.git("show", ":system/skills/use-bot/SKILL.md"), "staged")
        self.assertEqual(source.read_text(encoding="utf-8"), "working")

    def test_reinstall_keeps_original_hook_setting(self):
        self.git("config", "--local", "core.hooksPath", "my old hooks")
        self.bootstrap()
        self.bootstrap()
        self.assertEqual(self.git("config", "--local", "--get", "core.hooksPath"), ".githooks")
        self.bootstrap("--uninstall")
        self.assertEqual(self.git("config", "--local", "--get", "core.hooksPath"), "my old hooks")

    def test_git_tracks_files_before_install_and_after_hook_removal(self):
        # 用无敏感内容的探针验证真实 Git 提交何时触发项目的 pre-commit。
        marker = self.repo / "scan-ran"
        (self.repo / "scripts/scan_secrets.py").write_text(
            'from pathlib import Path\nPath("scan-ran").touch()\n', encoding="utf-8")
        note = self.repo / "note.txt"
        note.write_text("initial", encoding="utf-8")
        self.git("add", "note.txt")
        self.git("commit", "-qm", "before install")
        self.assertFalse(marker.exists())
        self.bootstrap()
        note.write_text("edited", encoding="utf-8")
        self.assertEqual(self.git("diff", "--name-only"), "note.txt")
        self.assertFalse(marker.exists())
        self.git("commit", "-qam", "after install")
        self.assertTrue(marker.is_file())
        marker.unlink()
        self.bootstrap("--uninstall")
        note.write_text("still tracked", encoding="utf-8")
        self.assertEqual(self.git("diff", "--name-only"), "note.txt")
        self.git("commit", "-qam", "after uninstall")
        self.assertFalse(marker.exists())

    def test_uninstall_resumes_inherited_setting_without_changing_global_file(self):
        global_config = self.home / ".gitconfig"
        global_config.write_text("[core]\n\thooksPath = shared-hooks\n", encoding="utf-8")
        original = global_config.read_bytes()
        self.bootstrap()
        self.assertEqual(self.git("config", "--get", "core.hooksPath"), ".githooks")
        self.bootstrap("--uninstall")
        self.assertEqual(global_config.read_bytes(), original)
        self.assertNotIn("core.hookspath=", self.git("config", "--local", "--list").lower())
        self.assertEqual(self.git("config", "--get", "core.hooksPath"), "shared-hooks")

    def test_preexisting_matching_settings_survive(self):
        self.symlink(self.repo)
        self.git("config", "--local", "core.hooksPath", ".githooks")
        self.bootstrap()
        self.bootstrap("--uninstall")
        self.assertTrue(self.entry.samefile(self.repo))
        self.assertEqual(self.git("config", "--local", "--get", "core.hooksPath"), ".githooks")

    def test_user_changes_after_install_survive(self):
        self.bootstrap()
        self.git("config", "--local", "core.hooksPath", "other-hooks")
        self.entry.rename(self.home / "old-link")
        other = self.home / "other"
        other.mkdir()
        self.symlink(other)
        self.bootstrap("--uninstall")
        self.assertTrue(self.entry.samefile(other))
        self.assertEqual(self.git("config", "--local", "--get", "core.hooksPath"), "other-hooks")

    def test_real_home_directory_survives(self):
        self.env["MY_AI_AGENTS_HOME"] = str(self.repo)
        self.bootstrap()
        self.bootstrap("--uninstall")
        self.assertTrue((self.repo / ".githooks/pre-commit").is_file())
