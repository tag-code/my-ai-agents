"""用临时档案验证索引的内容、生命周期及检索范围。"""
import contextlib
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import catalog


class TestMemoryIndex(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = self.root / "INDEX.md"
        self.role = "workspace/bots/ops/"
        self.memory = self.role + "MEMORY.md"
        self.case = self.role + "incidents/2026-12-23-redis.md"
        self.write(self.role + "SOUL.md", "# 角色定位：运维\n## 职责范围\n- Linux 与网络排障\n")
        self.write(self.memory, "# 记忆\n> - [2026-01-01][模板][已验证] 示例\n- （暂无）\n")
        self.write(self.role + "incidents/_TEMPLATE.md", "# 案例模板")
        self.write("workspace/skills/report/SKILL.md", "---\nname: report\ndescription: 编写月报\n---\n")
        patch = mock.patch.object(catalog, "REPO_DIR", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, rel, value):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return path

    def cli(self, *args, status=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = catalog.main(list(args))
        self.assertEqual(rc, status, out.getvalue())
        return out.getvalue()

    def snapshot(self):
        self.cli("--write")
        return self.index.read_text(encoding="utf-8")

    def test_example_profile_is_never_personal_data(self):
        self.write("workspace/example-profile/PREFERENCES.md", "- [2026-12-01] 模板偏好\n")
        self.write("workspace/example-profile/memory/long-term-goals.md", "- [2026-12-01] 模板目标\n")
        self.assertNotIn("profile/", self.snapshot())
        self.cli("--check")
        self.assertIn("未找到", self.cli("--search", "模板", "--profile"))
        self.assertFalse((self.root / "workspace/profile").exists())
        self.assertFalse((self.root / "workspace/example-profile/INDEX.md").exists())

    def test_init_profile_copies_only_empty_starters_and_preserves_existing_records(self):
        source = Path(__file__).resolve().parents[1] / "workspace/example-profile"
        template = self.root / "workspace/example-profile"
        shutil.copytree(source, template)
        self.write("workspace/example-profile/memory/draft.md", "- [2026-12-01] 不应导入\n")
        profile = self.root / "workspace/profile"
        self.cli("--init-profile")
        self.cli("--check")
        self.assertIn("workspace/profile/INDEX.md", self.index.read_text(encoding="utf-8"))
        self.assertEqual({p.relative_to(profile).as_posix() for p in profile.rglob("*") if p.is_file()}, {
            "INDEX.md", "PREFERENCES.md", "MEMORY.md", "preferences/collaboration.md",
            "preferences/deliverable-formats.md", "memory/background-and-experience.md",
            "memory/conventions-and-terms.md", "memory/long-term-goals.md",
        })
        self.assertIn("memory/long-term-goals.md", (profile / "INDEX.md").read_text(encoding="utf-8"))
        self.assertFalse((template / "INDEX.md").exists())
        prefs = self.write("workspace/profile/PREFERENCES.md", "- [2026-12-01] 我的偏好\n")
        (profile / "memory/long-term-goals.md").unlink()
        before = {p: p.read_bytes() for p in profile.rglob("*") if p.is_file()}
        self.cli("--init-profile")
        self.assertEqual(before, {p: p.read_bytes() for p in profile.rglob("*") if p.is_file()})
        self.assertNotEqual(prefs.read_bytes(), (template / "PREFERENCES.md").read_bytes())
        self.assertIn("workspace/profile/PREFERENCES.md", self.cli("--search", "我的偏好", "--profile"))

    def test_init_profile_rejects_populated_template_without_partial_creation(self):
        source = Path(__file__).resolve().parents[1] / "workspace/example-profile"
        shutil.copytree(source, self.root / "workspace/example-profile")
        topic = self.write("workspace/example-profile/memory/long-term-goals.md", "- [2026-12-01] 别人的记录\n")
        output = self.cli("--init-profile", status=1)
        self.assertNotIn("别人的记录", output)
        self.assertFalse((self.root / "workspace/profile").exists())
        topic.unlink()
        self.cli("--init-profile", status=1)
        self.assertFalse((self.root / "workspace/profile").exists())

    def test_init_profile_rejects_source_and_destination_links(self):
        source = Path(__file__).resolve().parents[1] / "workspace/example-profile"
        template = self.root / "workspace/example-profile"
        shutil.copytree(source, template)
        profile = self.root / "workspace/profile"
        target = self.root / "outside"
        target.mkdir()
        try:
            profile.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持创建软链接")
        self.cli("--init-profile", status=1)
        self.assertEqual(list(target.iterdir()), [])
        profile.unlink()
        (template / "memory").rename(target / "memory")
        (template / "memory").symlink_to(target / "memory", target_is_directory=True)
        self.cli("--init-profile", status=1)
        self.assertFalse(profile.exists())

    def test_new_changed_deleted_and_reordered_memory(self):
        self.cli("--check", status=1)
        self.assertFalse(self.index.exists())
        first = self.snapshot()
        self.assertIn(self.role + "SOUL.md", first)
        self.assertIn("workspace/skills/report/SKILL.md", first)
        self.assertIn("Linux", first)
        for ignored in ("模板", "暂无）", "示例"):
            self.assertNotIn(ignored, first)
        line = "- [2026-12-24][内部来源][待验证] Redis 连接耗尽\n"
        self.write(self.memory, "# 经验\n" + line)
        self.cli("--check", status=1)
        self.assertEqual(self.index.read_text(encoding="utf-8"), first)
        second = self.snapshot()
        self.assertIn(self.memory + "#L2", second)
        self.assertIn("Redis 连接耗尽", second)
        self.assertIn("待验证", second)
        self.assertNotIn("内部来源", second)
        self.cli("--check")
        mtime = self.index.stat().st_mtime_ns
        self.assertEqual(self.snapshot(), second)
        self.assertEqual(mtime, self.index.stat().st_mtime_ns)
        self.write(self.memory, "# 经验\n\n" + line.replace("Redis", "MySQL").replace("待验证", "已验证"))
        self.assertIn(self.memory + "#L3", self.cli("--search", "mysql 已验证"))
        third = self.snapshot()
        self.assertNotIn("Redis", third)
        self.assertIn("MySQL", third)
        self.write(self.memory, "# 记忆\n")
        self.assertNotIn("MySQL", self.snapshot())

    def test_incident_metadata_keywords_and_dangling_links(self):
        name = Path(self.case).name
        self.write(self.memory, f"- [2026-12-23][实验][已验证] 超时排查（详情：incidents/{name}）\n")
        detail = self.write(self.case, "# 连接池告警\n- 日期：2026-12-23\n- 状态：已验证\n"
                                      "- 关键词：Redis，maxclients\n## 根因\n内部日志原文\n")
        other = self.role + "incidents/2026-12-20-dns.md"
        self.write(other, "# DNS 解析异常\n")
        index = self.snapshot()
        for expected in ("超时排查", "连接池告警", "maxclients", self.case, other, "DNS 解析异常"):
            self.assertIn(expected, index)
        self.assertNotIn("内部日志原文", index)
        found = self.cli("--search", "ops MAXCLIENTS")
        self.assertIn(self.case, found)
        self.assertIn(self.memory + "#L1", found)
        self.assertNotIn(other, found)
        detail.unlink()
        updated = self.snapshot()
        self.assertNotIn("](" + self.case + ")", updated)
        self.assertNotIn("maxclients", updated)
        self.assertIn("缺失", updated)

    def test_personal_content_is_only_searchable_with_explicit_flag_and_never_printed(self):
        private = "workspace/profile/MEMORY.md"
        prefs = "workspace/profile/PREFERENCES.md"
        self.write(private, "# 个人记忆\n## 私人栏目\n- [2026-12-26] 个人主题 — 私有目标\n")
        self.write(prefs, "# 偏好\n- [2026-10-11] 长期习惯\n")
        index = self.snapshot()
        self.assertIn("](workspace/profile/INDEX.md)", index)
        self.assertNotIn(private, index)
        self.assertNotIn(prefs, index)
        result = self.cli("--search", "个人主题", "--profile")
        self.assertIn(private + "#L3", result)
        self.assertNotIn(prefs, result)
        for content in ("私人栏目", "个人主题", "私有目标", "长期习惯", "2026-12-26"):
            self.assertNotIn(content, index + result)
        self.assertNotIn(private, self.cli("--search", "个人主题"))
        self.write(private, "# 个人记忆\n")
        self.assertNotIn(private + "#L3", self.snapshot())

    def test_profile_index_groups_topics_without_copying_entries_or_titles(self):
        guide = self.root / "workspace/profile/INDEX.md"
        self.write("workspace/profile/PREFERENCES.md", "- [2026-11-01] 通用习惯\n")
        self.write("workspace/profile/MEMORY.md", "- [2026-11-03] 个人记录\n")
        self.write("workspace/profile/preferences/交付格式.md", "# 私人标题\n- [2026-11-01] 排版习惯\n")
        goal = self.write("workspace/profile/memory/长期目标.md", "# 私人标题\n```\n- [2026-12-01] 忽略示例\n```\n"
                          "- [2026-13-01] 无效日期\n- [2026-12-01] 学习 — 练习演讲\n")
        self.cli("--check", status=1)
        self.assertFalse(guide.exists())
        public = self.snapshot()
        self.assertIn("](workspace/profile/INDEX.md)", public)
        self.assertNotIn("长期目标", public)
        self.assertNotIn("workspace/profile/memory/", public)
        local = guide.read_text(encoding="utf-8")
        for rel in ("PREFERENCES.md", "MEMORY.md", "preferences/交付格式.md", "memory/长期目标.md"):
            self.assertIn("](" + rel + ")", local)
        self.assertEqual(local.count("1 条"), 4)
        for text in ("通用习惯", "个人记录", "私人标题", "排版习惯", "2026-12-01", "练习演讲", "#L6"):
            self.assertNotIn(text, public + local)
        self.cli("--check")
        before = guide.stat().st_mtime_ns
        self.snapshot()
        self.assertEqual(before, guide.stat().st_mtime_ns)
        goal.unlink()
        self.cli("--check", status=1)
        self.assertEqual(local, guide.read_text(encoding="utf-8"))
        self.assertEqual(public, self.snapshot())
        self.assertNotIn("长期目标", guide.read_text(encoding="utf-8"))

    def test_private_search_covers_mixed_layout_and_ignores_non_topic_files(self):
        for rel in ("memory/长期目标.md", "preferences/report-layout.md", "PREFERENCES.md", "MEMORY.md",
                    "notes.md", "memory/.hidden.md", "memory/_template.md", "memory/README.md",
                    "preferences/external/more.md", "preferences/extra.txt"):
            self.write("workspace/profile/" + rel, "# 标题\n- [2026-11-01] 共同内容\n")
        self.assertNotIn("workspace/profile/", self.cli("--search", "共同内容"))
        private = self.cli("--search", "共同内容", "--profile")
        for rel in ("memory/长期目标.md", "preferences/report-layout.md", "PREFERENCES.md", "MEMORY.md"):
            self.assertIn("workspace/profile/" + rel + "#L2", private)
        self.assertEqual(private.count("#L2"), 4)
        self.assertNotIn("共同内容", private)
        self.assertNotIn("2026-11-01", private)
        self.assertIn("memory/长期目标.md#L2", self.cli("--search", "长期目标 共同内容", "--profile"))
        self.assertFalse((self.root / "workspace/profile/INDEX.md").exists())

    def test_large_profiles_keep_indexes_and_topic_only_queries_short(self):
        rows = "".join(f"- [2026-11-01] 条目{i} — 内容\n" for i in range(10000))
        old = self.write("workspace/profile/MEMORY.md", rows)
        public = self.snapshot()
        self.assertIn("](workspace/profile/INDEX.md)", public)
        self.assertNotIn("MEMORY.md#L10000", public)
        self.assertIn("workspace/profile/MEMORY.md#L10000", self.cli("--search", "条目9999", "--profile"))
        old.unlink()
        self.write("workspace/profile/memory/long-term-goals.md", rows)
        self.snapshot()
        guide = (self.root / "workspace/profile/INDEX.md").read_text(encoding="utf-8")
        self.assertIn("10000 条", guide)
        self.assertEqual(guide.count("[长期目标](memory/long-term-goals.md)"), 1)
        for keyword in ("长期目标", "long-term-goals", "long-term-goals.md"):
            result = self.cli("--search", keyword, "--profile")
            self.assertEqual(len(result.splitlines()), 1)
            self.assertIn("workspace/profile/memory/long-term-goals.md", result)
        self.assertIn("long-term-goals.md#L10000", self.cli("--search", "长期目标 条目9999", "--profile"))

    def test_profile_index_preserves_handwritten_files_and_skips_links(self):
        guide = self.write("workspace/profile/INDEX.md", "# 手写目录\n")
        self.write("workspace/profile/MEMORY.md", "# 个人记忆\n")
        self.cli("--write", status=1)
        self.assertEqual(guide.read_text(encoding="utf-8"), "# 手写目录\n")
        self.assertFalse(self.index.exists())
        outside = self.write("outside/record.md", "- [2026-11-01] 不可见内容\n")
        guide.unlink()
        try:
            guide.symlink_to(outside)
            (guide.parent / "memory").symlink_to(outside.parent, target_is_directory=True)
            (guide.parent / "preferences").mkdir()
            (guide.parent / "preferences/test.md").symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("系统无法创建链接")
        self.cli("--write", status=1)
        self.assertIn("不可见内容", outside.read_text(encoding="utf-8"))
        guide.unlink()
        self.assertIn("未找到", self.cli("--search", "不可见内容", "--profile"))
        self.snapshot()
        self.assertNotIn("record.md", guide.read_text(encoding="utf-8"))
        self.assertNotIn("test.md", guide.read_text(encoding="utf-8"))

    def test_search_is_live_and_does_not_create_files(self):
        self.assertIn("workspace/skills/report/SKILL.md", self.cli("--search", "月报"))
        self.assertIn(self.role + "SOUL.md", self.cli("--search", "网络"))
        self.write(self.memory, "- [2026-12-23][测试][已验证] " + "长" * 120 + "分片故障\n")
        self.assertIn(self.memory + "#L1", self.cli("--search", "分片故障"))
        self.assertFalse(self.index.exists())
        self.assertIn("未找到", self.cli("--search", "没有这条"))

    def test_never_echo_secrets_even_after_truncation_or_in_case_keywords(self):
        marker = "example" + "Sensitive" + "Value"
        unsafe = 'password' + ' = "' + marker + '"'
        self.write(self.memory, "- [2026-12-23][例][已验证] " + "长" * 99 + unsafe + "\n")
        self.write(self.case, "# 问题分析\n- 关键词：" + unsafe + "\n## 根因\n日志\n")
        material = self.snapshot() + self.cli("--search", "ops")
        self.assertNotIn(marker, material)
        self.assertNotIn("长" * 12, material)

    def test_no_link_traversal_and_no_overwriting_custom_index(self):
        self.write("INDEX.md", "# 手工笔记\n")
        self.cli("--write", status=1)
        self.assertEqual(self.index.read_text(encoding="utf-8"), "# 手工笔记\n")
        self.index.unlink()
        external = self.write("other.md", "- [2026-12-23][其他][已验证] 私密数据\n")
        path = self.root / self.memory
        path.unlink()
        try:
            path.symlink_to(external)
        except (OSError, NotImplementedError):
            self.skipTest("系统无法创建链接")
        self.assertNotIn("私密数据", self.snapshot())
        self.index.unlink()
        self.index.symlink_to(external)
        self.cli("--write", status=1)
        self.assertIn("私密数据", external.read_text(encoding="utf-8"))

    def test_search_by_role_title_and_secondary_responsibility(self):
        self.write(self.role + "SOUL.md", "# 角色定位：运维专家\n## 职责范围\n- Linux\n- 云原生故障分析\n")
        self.write(self.memory, "- [2026-12-23][模拟][已验证] 数据持久化\n")
        self.assertIn(self.role + "SOUL.md", self.cli("--search", "云原生"))
        self.assertIn(self.memory + "#L1", self.cli("--search", "运维 持久化"))

    def test_fenced_examples_not_real_records_and_inconsistent_case_status_is_visible(self):
        entry = "- [2026-12-23][来源][已验证] "
        self.write(self.memory, "```md\n" + entry + "例子\n```\n" + entry +
                   "排障（详情：incidents/2026-12-23-redis.md）\n")
        self.write(self.case, "# Redis 持久化\n- 状态：待验证\n- 关键词：AOF\n## 根因\n不公开")
        index = self.snapshot()
        self.assertNotIn("例子", index)
        self.assertIn("状态不一致", index)
        self.assertIn("AOF", index)
        self.assertNotIn("不公开", index)

    def test_expert_links_only_point_to_existing_directories_and_permissions(self):
        self.write(self.role + "permissions/README.md", "操作限制正文")
        self.write("workspace/bots/author/SOUL.md", "# 写作专家")
        index = self.snapshot()
        self.assertIn("](workspace/bots/ops/incidents/)", index)
        self.assertIn("](workspace/bots/ops/permissions/README.md)", index)
        self.assertNotIn("操作限制正文", index)
        self.assertNotIn("](workspace/bots/author/incidents/)", index)
        self.assertNotIn("](workspace/bots/author/permissions/README.md)", index)
