"""my-ai-agents 脚本标准库回归测试（零第三方依赖）。

运行：python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _common  # noqa: E402
import bootstrap  # noqa: E402
import doctor  # noqa: E402
import link_skills  # noqa: E402
import lint_bot  # noqa: E402
import new_bot  # noqa: E402
import scan_secrets  # noqa: E402
import sync  # noqa: E402


class TestSecretDetection(unittest.TestCase):
    def test_detects_real_secrets_and_quoted_literals(self) -> None:
        aws_key = "AKIA" + "0123456789ABCDEF"
        gh_tok = "ghp_" + ("a" * 36)
        pw_line = "pass" + 'word = "abcd1234efgh"'
        quoted_caps = "pass" + 'word = "SUPER_SECRET_PASSWORD"'
        multi_kv = "token = API_TOKEN, " + "secret = " + "real_secret_99"

        for sample in (aws_key, gh_tok, pw_line, quoted_caps, multi_kv):
            with self.subTest(sample=sample):
                self.assertTrue(_common.is_secret_line(sample))

    def test_allows_env_var_names_masks_and_allow_mark(self) -> None:
        allowed_lines = [
            "password = DB_PASSWORD",
            "api_key: STRIPE_API_KEY",
            "改为 `password = DB_PASSWORD`，不要写明文。",
            "password = ********",
            'token: "xxxxxxxx"',
            "token = Bearer",
            "pass" + 'word = "abcd1234efgh"  # gitleaks:allow',
        ]
        for sample in allowed_lines:
            with self.subTest(sample=sample):
                self.assertFalse(_common.is_secret_line(sample))


class TestStagedDiffLineNumbers(unittest.TestCase):
    def test_scan_diff_text_reports_real_file_lines(self) -> None:
        fake_secret = "api_key = " + '"real_key_123456"'
        diff = "\n".join([
            "diff --git a/workspace/bots/example-ops-expert/MEMORY.md b/workspace/bots/example-ops-expert/MEMORY.md",
            "--- a/workspace/bots/example-ops-expert/MEMORY.md",
            "+++ b/workspace/bots/example-ops-expert/MEMORY.md",
            "@@ -10,0 +11,2 @@",
            "+- 正常说明行",
            f"+{fake_secret}",
            "@@ -40,1 +42,1 @@",
            "-旧内容",
            f"+{fake_secret}",
        ])
        hits = scan_secrets.scan_diff_text(diff)
        self.assertEqual([n for n, _ in hits], [12, 42])

    def test_scan_staged_end_to_end_in_git_repo(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git_env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init"], cwd=str(repo), check=True, stdout=subprocess.DEVNULL)
            doc = repo / "MEMORY.md"
            doc.write_text("".join(f"line {i}\n" for i in range(1, 21)), encoding="utf-8")
            subprocess.run(["git", "add", "MEMORY.md"], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), env=git_env, check=True, stdout=subprocess.DEVNULL)

            lines = doc.read_text(encoding="utf-8").splitlines()
            lines.insert(14, "pass" + 'word = "abcd1234efgh"')  # 插入为第 15 行
            doc.write_text("\n".join(lines) + "\n", encoding="utf-8")
            subprocess.run(["git", "add", "MEMORY.md"], cwd=str(repo), check=True)

            with mock.patch.object(_common, "REPO_DIR", repo):
                results = scan_secrets.scan_staged()
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0][0], "MEMORY.md")
            self.assertEqual([n for n, _ in results[0][1]], [15])


class TestBootstrapAndBuiltinSkills(unittest.TestCase):
    def test_bootstrap_isolated_init_and_four_builtin_skills(self) -> None:
        # 1. 仓库内置 4 个技能均应可发现且通过体检
        names = {p.name for p in _common.list_skills()}
        self.assertTrue({"use-bot", "create-bot", "update-bot", "manage-agents"}.issubset(names))
        rep = lint_bot.Report()
        with contextlib.redirect_stdout(io.StringIO()):
            for sdir in _common.list_skills():
                lint_bot.lint_skill(sdir, rep)
        self.assertEqual(rep.errors, 0)
        self.assertEqual(rep.warnings, 0)

        # 2. 未知参数应被拒绝且不产生任何链接副作用
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "unlinked-home"
            with mock.patch.dict(os.environ, {"MY_AI_AGENTS_HOME": str(fake_home)}):
                with mock.patch.object(sys, "argv", ["bootstrap.py", "--unknown"]):
                    with contextlib.redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit) as ctx:
                            bootstrap.main()
                    self.assertNotEqual(ctx.exception.code, 0)
            self.assertFalse(fake_home.exists())

            # 3. 在隔离临时 git 仓库中测试 bootstrap 初始化软链与 hooksPath
            if shutil.which("git"):
                repo = Path(tmp) / "repo"
                (repo / ".githooks").mkdir(parents=True)
                (repo / ".githooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                (repo / "scripts").mkdir(parents=True)
                subprocess.run(["git", "init"], cwd=str(repo), check=True, stdout=subprocess.DEVNULL)
                home_link = Path(tmp) / "my-ai-agents-link"
                with mock.patch.object(_common, "REPO_DIR", repo), \
                     mock.patch.object(bootstrap, "REPO_DIR", repo), \
                     mock.patch.dict(os.environ, {"MY_AI_AGENTS_HOME": str(home_link)}), \
                     mock.patch.object(sys, "argv", ["bootstrap.py"]):
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(bootstrap.main(), 0)
                self.assertTrue(_common.same_path(home_link, repo))
                hooks_val = subprocess.run(
                    ["git", "config", "--get", "core.hooksPath"],
                    cwd=str(repo), check=True, stdout=subprocess.PIPE, encoding="utf-8",
                ).stdout.strip()
                self.assertEqual(hooks_val, ".githooks")


class TestSyncDryRun(unittest.TestCase):
    def test_dry_run_does_not_mutate_real_git_index(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git_env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init"], cwd=str(repo), check=True, stdout=subprocess.DEVNULL)
            (repo / "README.md").write_text("v1\n", encoding="utf-8")
            (repo / "workspace" / "bots").mkdir(parents=True)
            (repo / "workspace" / "bots" / "note.md").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), env=git_env, check=True, stdout=subprocess.DEVNULL)

            # 用户事先暂存了 README.md，而 workspace/bots/note.md 尚未暂存
            (repo / "README.md").write_text("v2\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=str(repo), check=True)
            (repo / "workspace" / "bots" / "note.md").write_text("v2\n", encoding="utf-8")

            with mock.patch.object(_common, "REPO_DIR", repo), mock.patch.object(sync, "REPO_DIR", repo):
                with mock.patch.object(sys, "argv", ["sync.py", "--push", "-n"]):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        rc = sync.main()
            self.assertEqual(rc, 0)
            self.assertIn("workspace/bots/note.md", buf.getvalue())

            # 真实暂存区必须保持只有 README.md，workspace/bots/note.md 仍处于未暂存状态
            staged = subprocess.run(
                ["git", "diff", "--cached", "--name-only"],
                cwd=str(repo), check=True, stdout=subprocess.PIPE, encoding="utf-8",
            ).stdout.strip().splitlines()
            self.assertEqual(staged, ["README.md"])

    def test_push_lint_gate_tracking_and_rebase_guard(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git_env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init"], cwd=str(repo), check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "config", "user.name", "test"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo), check=True)
            bot = repo / "workspace" / "bots" / "demo"
            (bot / "incidents").mkdir(parents=True)
            (bot / "SOUL.md").write_text("# 角色定位：测试\n", encoding="utf-8")
            (bot / "MEMORY.md").write_text("# 记忆\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), env=git_env, check=True, stdout=subprocess.DEVNULL)

            with mock.patch.object(_common, "REPO_DIR", repo), mock.patch.object(sync, "REPO_DIR", repo):
                bare_origin = Path(tmp) / "origin.git"
                subprocess.run(["git", "init", "--bare", str(bare_origin)], check=True, stdout=subprocess.DEVNULL)
                subprocess.run(["git", "remote", "add", "origin", str(bare_origin)], cwd=str(repo), check=True)

                # 1. 格式错误的记忆条目应被体检拦下，不产生新提交
                (bot / "MEMORY.md").write_text("# 记忆\n- [格式错误] 缺字段\n", encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.object(sys, "argv", ["sync.py", "--push", "-m", "bad"]):
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        self.assertEqual(sync.main(), 1)
                self.assertIn("提交已阻止", err.getvalue())
                cnt = subprocess.run(
                    ["git", "rev-list", "--count", "HEAD"], cwd=str(repo), check=True, stdout=subprocess.PIPE, encoding="utf-8",
                ).stdout.strip()
                self.assertEqual(cnt, "1")

                # 2. 修正后可以推送到空的本地测试远端并建立跟踪
                (bot / "MEMORY.md").write_text("# 记忆\n- [2026-12-23][压测][已验证] 正常经验\n", encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.object(sys, "argv", ["sync.py", "--push", "-m", "docs: ok"]):
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        self.assertEqual(sync.main(), 0)
                self.assertEqual(_common.git("rev-parse", "@{u}").stdout, _common.git("rev-parse", "HEAD").stdout)

                # 3. 再次运行无任何改动时直接退出
                out = io.StringIO()
                with mock.patch.object(sys, "argv", ["sync.py", "--push"]):
                    with contextlib.redirect_stdout(out):
                        self.assertEqual(sync.main(), 0)
                self.assertIn("没有需要上传的改动", out.getvalue())

                # 4. 损坏的 workspace/agents.json 应被提交前体检拦下
                (repo / "workspace" / "agents.json").write_text('{"agents": {"bad": {"entry": "{unknown_var}"}}}\n', encoding="utf-8")
                err = io.StringIO()
                with mock.patch.object(sys, "argv", ["sync.py", "--push", "-m", "bad agents"]):
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        self.assertEqual(sync.main(), 1)
                self.assertIn("提交已阻止", err.getvalue())
                (repo / "workspace" / "agents.json").unlink()

                # 5. 存在未完成 rebase 时应立即拒绝执行
                (repo / ".git" / "rebase-merge").mkdir()
                err = io.StringIO()
                with mock.patch.object(sys, "argv", ["sync.py", "--push"]):
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        self.assertEqual(sync.main(), 1)
                self.assertIn("未完成的 git rebase", err.getvalue())


class TestDoctorHookPermission(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "POSIX 可执行权限检查仅适用于非 Windows")
    def test_detects_non_executable_pre_commit_hook(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init"], cwd=str(repo), check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=str(repo), check=True)
            hook = repo / ".githooks" / "pre-commit"
            hook.parent.mkdir(parents=True)
            hook.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            hook.chmod(0o644)
            (repo / "workspace").mkdir()
            (repo / "system").mkdir()
            shutil.copy2(str(REPO_ROOT / "system" / "agents.json"), str(repo / "system" / "agents.json"))

            with mock.patch.object(_common, "REPO_DIR", repo), \
                 mock.patch.object(_common, "AGENTS_FILE", repo / "workspace" / "agents.json"), \
                 mock.patch.object(_common, "LOCAL_FILE", repo / "local.json"), \
                 mock.patch.object(_common, "SKILLS_DIR", repo / "workspace" / "skills"), \
                 mock.patch.object(doctor, "REPO_DIR", repo), \
                 mock.patch.object(doctor, "SKILLS_DIR", repo / "workspace" / "skills"), \
                 mock.patch.dict(os.environ, {"MY_AI_AGENTS_HOME": str(repo), "HOME": tmp, "USERPROFILE": tmp}):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = doctor.main()
                self.assertEqual(rc, 1)
                self.assertIn("缺少可执行权限", out.getvalue())

                hook.chmod(0o755)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = doctor.main()
                self.assertEqual(rc, 0, out.getvalue())
                self.assertIn("提交钩子已启用", out.getvalue())

                skill = repo / "workspace" / "skills" / "demo"
                skill.mkdir(parents=True)
                (skill / "SKILL.md").write_text("demo", encoding="utf-8")
                target = repo / "agent" / "skills"
                _common.save_local({"link_skills": {"dirs": [str(target)], "skills": ["demo"]}})
                _common.link_dir(repo / "skills" / "demo", target / "demo")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(doctor.main(), 1)
                self.assertIn("断链 demo", out.getvalue())
                self.assertIn("link_skills.py --saved --dry-run", out.getvalue())
                self.assertFalse((target / "demo").exists())


class TestLintBotAndSkills(unittest.TestCase):
    def test_date_status_incident_links_and_skill_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bots_dir = root / "workspace" / "bots"
            skills_dir = root / "workspace" / "skills"
            bot = bots_dir / "demo-bot"
            (bot / "incidents").mkdir(parents=True)
            (bot / "SOUL.md").write_text("# 角色定位：测试\n", encoding="utf-8")
            (bot / "incidents" / "_TEMPLATE.md").write_text("# tpl\n", encoding="utf-8")
            (bot / "incidents" / "2026-01-01-ok.md").write_text("# ok\n", encoding="utf-8")
            (bot / "incidents" / "2026-01-02-orphan.md").write_text("# orphan\n", encoding="utf-8")

            (bot / "MEMORY.md").write_text("\n".join([
                "# 长期记忆",
                "> 条目格式：`- [YYYY-MM-DD][来源][已验证|待验证] 内容（详情：incidents/xxx.md）`",
                "- [2020-01-01][压测][已验证] 之前[待验证]的结论已确认（详情：incidents/2026-01-01-ok.md）",
                "- [2026-02-30][压测][已验证] 非法日期应报错",
                "- [2026-01-03][压测][已验证] 断链应报错（详情：incidents/2026-01-03-missing.md）",
            ]) + "\n", encoding="utf-8")

            bad_skill = skills_dir / "bad-skill"
            bad_skill.mkdir(parents=True)
            (bad_skill / "SKILL.md").write_text("# 没有 frontmatter\n", encoding="utf-8")

            good_skill = skills_dir / "good-skill"
            good_skill.mkdir(parents=True)
            (good_skill / "SKILL.md").write_text(
                "---\nname: good-skill\ndescription: >-\n  多行描述也能解析\n---\n# 正文\n",
                encoding="utf-8",
            )

            rep = lint_bot.Report()
            buf = io.StringIO()
            with mock.patch.object(lint_bot, "BOTS_DIR", bots_dir), mock.patch.object(lint_bot, "SKILLS_DIR", skills_dir):
                with contextlib.redirect_stdout(buf):
                    lint_bot.lint_role("demo-bot", rep, 150, date(2026, 11, 1), 30)
                    lint_bot.lint_skill(bad_skill, rep)
                    lint_bot.lint_skill(good_skill, rep)

            out = buf.getvalue()
            # 错误：非法日期 1 + 断链 1 + bad-skill 缺 frontmatter 1 = 3
            self.assertEqual(rep.errors, 3, out)
            # 警告：仅 orphan incident 1（2020-01-01 已验证条目正文含 [待验证] 不应误报过期）
            self.assertEqual(rep.warnings, 1, out)
            self.assertIn("2026-01-02-orphan.md 未在 MEMORY.md 中建立索引", out)


class TestNewBotDecoupled(unittest.TestCase):
    def test_generates_all_five_tiers_without_preset_bots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bots_dir = Path(tmp) / "workspace" / "bots"
            bots_dir.mkdir(parents=True)
            tpl_dir = Path(tmp) / "system" / "bots" / "_template"
            shutil.copytree(str(REPO_ROOT / "system" / "bots" / "_template"), str(tpl_dir))
            std_perms = {"README.md", "claude-settings.example.json", "codex-config.example.toml", "opencode.example.json"}

            with mock.patch.object(new_bot, "REPO_DIR", Path(tmp)), \
                 mock.patch.object(new_bot, "BOTS_DIR", bots_dir), \
                 mock.patch.object(new_bot, "TEMPLATE", tpl_dir):
                for role, risk, expected_files in (
                    ("ro-bot", "readonly", {"README.md"}),
                    ("doc-bot", "doc", std_perms),
                    ("dev-bot", "dev", std_perms),
                    ("collab-bot", "collab", std_perms),
                    ("ops-bot", "ops", std_perms | {"k8s-readonly-rbac.yaml"}),
                ):
                    with mock.patch.object(sys, "argv", ["new_bot.py", role, "--title", "测试专家", "--risk", risk]):
                        with contextlib.redirect_stdout(io.StringIO()):
                            self.assertEqual(new_bot.main(), 0)
                    perm_files = {p.name for p in (bots_dir / role / "permissions").iterdir() if p.is_file()}
                    self.assertEqual(perm_files, expected_files)
                    for f in (bots_dir / role).rglob("*"):
                        if f.is_file():
                            self.assertNotIn("{{", f.read_text(encoding="utf-8"))

                # doc 档位不应混入代码编译测试白名单或程序员术语
                doc_soul = (bots_dir / "doc-bot" / "SOUL.md").read_text(encoding="utf-8")
                self.assertIn("~/my-ai-agents/workspace/bots/doc-bot/", doc_soul)
                self.assertNotIn("Worktree", doc_soul)
                self.assertNotIn("数据库迁移", doc_soul)
                doc_claude = json.loads((bots_dir / "doc-bot" / "permissions" / "claude-settings.example.json").read_text(encoding="utf-8"))
                self.assertEqual(doc_claude["permissions"]["additionalDirectories"], ["~/my-ai-agents/workspace"])
                self.assertFalse(any("npm test" in x or "mvn test" in x for x in doc_claude["permissions"]["allow"]))

    def test_multi_risk_combination_conflict_resolution_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bots_dir = Path(tmp) / "workspace" / "bots"
            bots_dir.mkdir(parents=True)
            tpl_dir = Path(tmp) / "system" / "bots" / "_template"
            shutil.copytree(str(REPO_ROOT / "system" / "bots" / "_template"), str(tpl_dir))

            with mock.patch.object(new_bot, "REPO_DIR", Path(tmp)), \
                 mock.patch.object(new_bot, "BOTS_DIR", bots_dir), \
                 mock.patch.object(new_bot, "TEMPLATE", tpl_dir), \
                 mock.patch.object(lint_bot, "BOTS_DIR", bots_dir):

                # 1. doc,collab 组合：外发确认规则生效，审批策略取更严（edit=ask, approval_policy=untrusted）
                with mock.patch.object(sys, "argv", ["new_bot.py", "media-ops", "--title", "新媒体运营", "--risk", "collab, doc"]):
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(new_bot.main(), 0)
                media_soul = (bots_dir / "media-ops" / "SOUL.md").read_text(encoding="utf-8")
                self.assertIn("风险等级：`doc,collab`", media_soul)
                self.assertIn("文档创作 + 外部协同与发布", media_soul)
                self.assertIn("完整草稿", media_soul)
                self.assertEqual(media_soul.count("不读取、不输出 `.env*`"), 1)
                media_oc = json.loads((bots_dir / "media-ops" / "permissions" / "opencode.example.json").read_text(encoding="utf-8"))
                self.assertEqual(media_oc["permission"]["edit"], "ask")
                media_codex = (bots_dir / "media-ops" / "permissions" / "codex-config.example.toml").read_text(encoding="utf-8")
                self.assertIn('approval_policy = "untrusted"', media_codex)
                self.assertIn("/my-ai-agents/workspace/bots/media-ops", media_codex)

                # 2. dev,ops 组合：消解“不连接生产环境”矛盾，deny > ask > allow（git push 保持在 deny），附带 k8s RBAC
                with mock.patch.object(sys, "argv", ["new_bot.py", "fullstack", "--title", "全栈", "--risk", "ops,dev"]):
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(new_bot.main(), 0)
                fs_soul = (bots_dir / "fullstack" / "SOUL.md").read_text(encoding="utf-8")
                self.assertIn("风险等级：`dev,ops`", fs_soul)
                self.assertNotIn("不连接、不操作任何生产环境", fs_soul)
                self.assertIn("【只读排查类", fs_soul)
                self.assertTrue((bots_dir / "fullstack" / "permissions" / "k8s-readonly-rbac.yaml").is_file())
                fs_claude = json.loads((bots_dir / "fullstack" / "permissions" / "claude-settings.example.json").read_text(encoding="utf-8"))["permissions"]
                self.assertIn("Bash(git push:*)", fs_claude["deny"])
                self.assertNotIn("Bash(git push:*)", fs_claude["ask"])
                self.assertIn("Bash(pytest:*)", fs_claude["allow"])
                self.assertIn("Bash(kubectl get:*)", fs_claude["allow"])

                # 生成的复合专家应通过 lint_bot（0 错误）
                rep = lint_bot.Report()
                with contextlib.redirect_stdout(io.StringIO()):
                    lint_bot.lint_role("media-ops", rep, 150, date(2026, 11, 1), 30)
                    lint_bot.lint_role("fullstack", rep, 150, date(2026, 11, 1), 30)
                self.assertEqual(rep.errors, 0)

                # 3. readonly 与其他档位互斥、未知档位应报错退出
                for bad_risk in ("readonly,doc", "unknown-tier"):
                    with mock.patch.object(sys, "argv", ["new_bot.py", "bad-bot", "--risk", bad_risk]):
                        with contextlib.redirect_stderr(io.StringIO()):
                            with self.assertRaises(SystemExit) as ctx:
                                new_bot.main()
                        self.assertNotEqual(ctx.exception.code, 0)


class TestLinkSkillsBackupAndRestore(unittest.TestCase):
    def test_conflict_backup_and_unlink_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target_dir = root / "agent" / "skills"
            existing = target_dir / "create-bot"
            existing.mkdir(parents=True)
            marker = existing / "my-custom.txt"
            marker.write_text("keep-me", encoding="utf-8")
            local_file = root / "local.json"

            with mock.patch.object(_common, "LOCAL_FILE", local_file):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc_link = link_skills.main([
                        "--agents-none", "--dir", str(target_dir), "--skills", "create-bot", "--backup-conflicts",
                    ])
                self.assertEqual(rc_link, 0)
                self.assertTrue(_common.is_link(existing))
                self.assertTrue((root / "agent" / "__skills.bak" / "create-bot" / "my-custom.txt").is_file())

                with contextlib.redirect_stdout(io.StringIO()):
                    rc_unlink = link_skills.main([
                        "--unlink", "--agents-none", "--dir", str(target_dir), "--skills", "create-bot",
                    ])
                self.assertEqual(rc_unlink, 0)
                self.assertFalse(_common.is_link(existing))
                self.assertEqual(marker.read_text(encoding="utf-8"), "keep-me")


class TestAdoptSkills(unittest.TestCase):
    def test_adopt_preserves_nested_git_file_and_earlier_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "skills" / "demo"
            metadata = Path("vendor") / ".git"
            (src / "vendor").mkdir(parents=True)
            (src / metadata).write_text("gitdir: ../metadata\n", encoding="utf-8")
            (src / "SKILL.md").write_text("---\nname: demo\ndescription: demo\n---\n", encoding="utf-8")
            old = root / "__skills.bak" / "demo"
            old.mkdir(parents=True)
            (old / "marker").touch()
            dest = root / "repo" / "workspace" / "skills"
            out = io.StringIO()
            with mock.patch.object(link_skills, "SKILLS_DIR", dest), contextlib.redirect_stdout(out):
                ok, _ = link_skills.execute_adopt([("local", src, "本地目录", True)], False, False, {})
            self.assertTrue(ok, out.getvalue())
            self.assertTrue(_common.same_path(src, dest / "demo"))
            self.assertFalse((dest / "demo" / metadata).exists())
            self.assertTrue((old / "marker").exists())
            backups = list(old.parent.glob("demo.*"))
            self.assertEqual(len(backups), 1)
            self.assertIn(str(backups[0]), out.getvalue())
            self.assertEqual((backups[0] / metadata).read_text(encoding="utf-8"), "gitdir: ../metadata\n")

    def test_unreadable_subdirectory_aborts_adoption_without_replacing_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "skills" / "demo"
            hidden = src / "vendor"
            (hidden / ".git").mkdir(parents=True)
            (src / "SKILL.md").write_text("---\nname: demo\ndescription: demo\n---\n", encoding="utf-8")
            dest = root / "repo" / "workspace" / "skills"
            scandir = os.scandir

            def deny_vendor(path):
                if not isinstance(path, int) and _common.same_path(Path(path), hidden):
                    raise PermissionError("cannot read vendor")
                return scandir(path)

            with mock.patch.object(link_skills, "SKILLS_DIR", dest), \
                 mock.patch.object(os, "scandir", deny_vendor), contextlib.redirect_stdout(io.StringIO()):
                ok, _ = link_skills.execute_adopt([("local", src, "本地目录", True)], False, False, {})
            self.assertFalse(ok)
            self.assertFalse(_common.is_link(src))
            self.assertTrue((hidden / ".git").is_dir())
            self.assertFalse((dest / "demo").exists())

    def test_adopt_by_name_strips_nested_git_dereferences_symlinks_and_handles_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_skills = root / "repo" / "workspace" / "skills"
            repo_skills.mkdir(parents=True)
            local_file = root / "repo" / "local.json"

            agent_a = root / "agent_a" / "skills"
            agent_b = root / "agent_b" / "skills"
            agent_c = root / "agent_c" / "skills"
            for d in (agent_a, agent_b, agent_c):
                d.mkdir(parents=True)

            # 1. 带嵌套 .git 的本地技能
            s1 = agent_a / "my-local-skill"
            (s1 / ".git").mkdir(parents=True)
            (s1 / ".git" / "config").write_text('[remote "origin"]\n\turl = https://example.com/skill.git\n', encoding="utf-8")
            (s1 / "SKILL.md").write_text(
                "---\nname: my-local-skill\ndescription: 本地自建技能 v1\n---\n# v1\n",
                encoding="utf-8",
            )
            (s1 / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")

            # 2. 外部二次软链技能（模拟 npx skills add：agent_a/skills/ext-skill -> external_store/ext-skill）
            ext_store = root / "external_store" / "ext-skill"
            (ext_store / ".git").mkdir(parents=True)
            (ext_store / "SKILL.md").write_text(
                "---\nname: ext-skill\ndescription: 外部链接技能\n---\n# ext\n",
                encoding="utf-8",
            )
            _common.link_dir(ext_store, agent_a / "ext-skill")

            # 预设本机保存的默认目标（agent_a 与 agent_b）
            local_file.write_text(
                json.dumps({"link_skills": {"agents": [], "dirs": [str(agent_a), str(agent_b)], "skills": []}}),
                encoding="utf-8",
            )

            with mock.patch.object(_common, "SKILLS_DIR", repo_skills), \
                 mock.patch.object(link_skills, "SKILLS_DIR", repo_skills), \
                 mock.patch.dict(os.environ, {"HOME": tmp, "USERPROFILE": tmp}), \
                 mock.patch.object(_common, "LOCAL_FILE", local_file):

                # 按名称收编两个技能，并加 --saved 同步给 agent_b
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = link_skills.main([
                        "--agents-none", "--dir", str(agent_a),
                        "--adopt", "my-local-skill,ext-skill", "--saved",
                    ])
                self.assertEqual(rc, 0, out.getvalue())

                # 验证仓库中落盘的是真实目录、嵌套 .git 已被剥离
                adopted_s1 = repo_skills / "my-local-skill"
                self.assertTrue(adopted_s1.is_dir())
                self.assertFalse(_common.is_link(adopted_s1))
                self.assertFalse((adopted_s1 / ".git").exists())
                self.assertTrue((adopted_s1 / "helper.py").is_file())

                # 验证外部二次软链已被解引用为仓库内的真实文件
                adopted_ext = repo_skills / "ext-skill"
                self.assertTrue(adopted_ext.is_dir())
                self.assertFalse(_common.is_link(adopted_ext))
                self.assertTrue((adopted_ext / "SKILL.md").is_file())

                # 原目录的 Git 元数据和工作文件必须一起保留，外部链接则保留原目标即可。
                self.assertTrue(_common.is_link(agent_a / "my-local-skill"))
                self.assertTrue(_common.same_path(agent_a / "my-local-skill", adopted_s1))
                backup = root / "agent_a" / "__skills.bak" / "my-local-skill"
                self.assertTrue((backup / ".git" / "config").is_file())
                self.assertEqual((backup / "helper.py").read_text(encoding="utf-8"), "VALUE = 1\n")
                self.assertIn(str(backup), out.getvalue())
                self.assertNotIn("https://example.com/skill.git", out.getvalue())
                self.assertFalse(os.path.lexists(str(backup.parent / "ext-skill")))
                self.assertTrue((ext_store / ".git").is_dir())
                self.assertFalse((adopted_ext / ".git").exists())
                self.assertTrue(_common.same_path(agent_b / "my-local-skill", adopted_s1))
                self.assertTrue(_common.same_path(agent_b / "ext-skill", adopted_ext))

                # 3. 仓库已有同名技能时：不加 --force 默认跳过，加 --force 允许覆盖更新
                s1_v2 = agent_c / "my-local-skill"
                s1_v2.mkdir(parents=True)
                (s1_v2 / "SKILL.md").write_text(
                    "---\nname: my-local-skill\ndescription: 本地自建技能 v2\n---\n# v2\n",
                    encoding="utf-8",
                )
                with contextlib.redirect_stdout(io.StringIO()):
                    link_skills.main(["--adopt", str(s1_v2)])
                self.assertIn("v1", (adopted_s1 / "SKILL.md").read_text(encoding="utf-8"))

                with contextlib.redirect_stdout(io.StringIO()):
                    rc_force = link_skills.main(["--adopt", str(s1_v2), "--force"])
                self.assertEqual(rc_force, 0)
                self.assertIn("v2", (adopted_s1 / "SKILL.md").read_text(encoding="utf-8"))
                self.assertTrue(_common.same_path(s1_v2, adopted_s1))
                self.assertFalse((agent_c.parent / "__skills.bak").exists())

                # 4. 后续执行 --unlink 时应只移除软链，绝不把收编前的 v1 旧快照倒退覆盖回来
                with contextlib.redirect_stdout(io.StringIO()):
                    rc_un = link_skills.main([
                        "--unlink", "--agents-none", "--dir", str(agent_a), "--skills", "my-local-skill",
                    ])
                self.assertEqual(rc_un, 0)
                self.assertFalse(os.path.lexists(str(agent_a / "my-local-skill")))
                self.assertIn("v2", (adopted_s1 / "SKILL.md").read_text(encoding="utf-8"))
                self.assertTrue((backup / ".git" / "config").is_file())

                # 5. 误搭参数（--adopt + --skills / --save）与当前工作目录位于待替换目录内时应明确报错
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(link_skills.main(["--adopt", "--skills", "foo"]), 2)
                    self.assertEqual(link_skills.main(["--adopt", "foo", "--save"]), 2)

                in_cwd_skill = agent_c / "cwd-skill"
                in_cwd_skill.mkdir(parents=True)
                (in_cwd_skill / "SKILL.md").write_text(
                    "---\nname: cwd-skill\ndescription: cwd test\n---\n# cwd\n", encoding="utf-8",
                )
                old_cwd = os.getcwd()
                try:
                    os.chdir(str(in_cwd_skill))
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        self.assertEqual(link_skills.main(["--adopt", "."]), 2)
                    self.assertIn("当前终端工作目录", err.getvalue())
                finally:
                    os.chdir(old_cwd)

            # 4. 若用户手动把带 .git 的技能拖进 workspace/skills/，lint_bot 应报 ✗ 错误拦下
            manual_git = repo_skills / "manual-git-skill"
            (manual_git / ".git").mkdir(parents=True)
            (manual_git / "SKILL.md").write_text(
                "---\nname: manual-git-skill\ndescription: 手动拖入含 .git\n---\n# body\n",
                encoding="utf-8",
            )
            rep = lint_bot.Report()
            buf = io.StringIO()
            with mock.patch.object(lint_bot, "SKILLS_DIR", repo_skills):
                with contextlib.redirect_stdout(buf):
                    lint_bot.lint_skill(manual_git, rep)
            self.assertEqual(rep.errors, 1, buf.getvalue())
            self.assertIn("嵌套的 .git", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
