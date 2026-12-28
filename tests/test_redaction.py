"""密钥命中后，扫描和体检的所有诊断均应隐藏该行内容。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import lint_bot
import scan_secrets


# 只在内存中拼接模拟命中行。
MARKER = "sample-do-not-echo"
ASSIGNMENT = 'token = "' + MARKER + '"'


class TestSecretRedaction(unittest.TestCase):
    def test_file_scan_reports_location_without_source_line(self):
        output = io.StringIO()
        with mock.patch.object(scan_secrets, "read_text", return_value="header\n" + ASSIGNMENT), \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            self.assertEqual(scan_secrets.main(["--no-gitleaks", __file__]), 1)
        self.assertIn(Path(__file__).name, output.getvalue())
        self.assertIn("2:", output.getvalue())
        self.assertNotIn(MARKER, output.getvalue())

    def test_staged_scan_reports_real_line_without_credential(self):
        sample = "ghp_" + "a" * 36
        diff = "@@ -36,0 +37 @@\n+" + sample + "\n"
        output = io.StringIO()
        with mock.patch.object(scan_secrets, "git", side_effect=[
            SimpleNamespace(stdout="MEMORY.md\0"), SimpleNamespace(stdout=diff),
        ]), contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            self.assertEqual(scan_secrets.main(["--no-gitleaks", "--staged"]), 1)
        self.assertIn("MEMORY.md", output.getvalue())
        self.assertIn("37:", output.getvalue())
        self.assertNotIn(sample, output.getvalue())

    def test_memory_errors_and_warnings_do_not_repeat_secret(self):
        memory = (
            "- [格式错误] {{TODO}} <!-- create-bot: 10.0.0.1 " + ASSIGNMENT + "\n"
            "- [2026-02-30][测试][已验证] " + ASSIGNMENT + "\n"
            'token = "' + 'incidents/' + MARKER + '.md"\n'
        )
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            bots = Path(tmp) / "workspace/bots"
            role = bots / "demo"
            (role / "incidents").mkdir(parents=True)
            (role / "SOUL.md").touch()
            (role / "MEMORY.md").touch()
            with mock.patch.object(lint_bot, "BOTS_DIR", bots), \
                 mock.patch.object(lint_bot, "read_text", side_effect=lambda p: memory if p.name == "MEMORY.md" else ""), \
                 contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                self.assertEqual(lint_bot.main(["demo"]), 1)
        for expected in ("MEMORY.md:1", "MEMORY.md:2", "MEMORY.md:3", "密钥", "格式", "日期",
                         "内网地址", "占位符", "create-bot", "详情文件不存在"):
            self.assertIn(expected, output.getvalue())
        self.assertNotIn(MARKER, output.getvalue())

    def test_skill_name_mismatch_and_placeholder_do_not_repeat_secret(self):
        text = "---\nname: " + ASSIGNMENT + "\ndescription: demo\n---\n{{TODO}} " + ASSIGNMENT
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            skill = Path(tmp) / "demo"
            skill.mkdir()
            (skill / "SKILL.md").touch()
            rep = lint_bot.Report()
            with mock.patch.object(lint_bot, "read_text", return_value=text), \
                 contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                lint_bot.lint_skill(skill, rep)
        for expected in ("SKILL.md:2", "SKILL.md:5", "密钥", "占位符", "不一致"):
            self.assertIn(expected, output.getvalue())
        self.assertNotIn(MARKER, output.getvalue())
