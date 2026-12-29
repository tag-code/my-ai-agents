"""验证 system/ 与 workspace/ 双层分离架构：技能顺序与同名覆盖、双层 agents.json、静态示例隔离与收编边界。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Tuple
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import _common  # noqa: E402
import catalog  # noqa: E402
import link_skills  # noqa: E402


class TestSystemAndWorkspaceTiers(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.repo = base / "repo"
        self.sys_skills = self.repo / "system/skills"
        self.ws_skills = self.repo / "workspace/skills"
        self.sys_bots = self.repo / "system/bots"
        self.ws_bots = self.repo / "workspace/bots"
        self.target = base / "agent/skills"
        for d in (self.sys_skills, self.ws_skills, self.sys_bots, self.ws_bots, self.target):
            d.mkdir(parents=True)

        (self.repo / "system/agents.json").write_text(
            json.dumps({
                "agents": {
                    "claude": {"label": "Claude", "skills_dir": "~/claude/skills"},
                    "codex": {"label": "Codex", "skills_dir": "~/codex/skills"},
                }
            }),
            encoding="utf-8",
        )
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.dict(os.environ, {"HOME": str(base), "USERPROFILE": str(base)}))
        stack.enter_context(mock.patch.multiple(
            _common,
            REPO_DIR=self.repo,
            SKILLS_DIR=self.ws_skills,
            AGENTS_FILE=self.repo / "workspace/agents.json",
            LOCAL_FILE=self.repo / "local.json",
        ))
        stack.enter_context(mock.patch.object(link_skills, "SKILLS_DIR", self.ws_skills))
        stack.enter_context(mock.patch.object(catalog, "REPO_DIR", self.repo))

    def make_skill(self, tier_dir: Path, name: str, desc: str) -> Path:
        d = tier_dir / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")
        return d

    def run_link(self, *args: str) -> Tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = link_skills.main(list(args))
        return rc, buf.getvalue()

    def test_system_skills_linked_before_workspace_and_override_relinks_cleanly(self) -> None:
        # 故意让 workspace 技能按字母序排在 system 技能前面（a-user vs z-builtin），验证仍先链 system 再链 workspace
        sys_z = self.make_skill(self.sys_skills, "z-builtin", "system z")
        sys_use = self.make_skill(self.sys_skills, "use-bot", "system use-bot")
        ws_a = self.make_skill(self.ws_skills, "a-user", "user a")

        ordered = _common.list_skills()
        self.assertEqual([p.name for p in ordered], ["use-bot", "z-builtin", "a-user"])

        rc, out = self.run_link("--agents-none", "--dir", str(self.target), "--save")
        self.assertEqual(rc, 0, out)
        self.assertTrue(_common.same_path(self.target / "z-builtin", sys_z))
        self.assertTrue(_common.same_path(self.target / "use-bot", sys_use))
        self.assertTrue(_common.same_path(self.target / "a-user", ws_a))

        # 用户在 workspace/skills/use-bot 创建同名技能覆盖内置：自动 relink 到 workspace，无需 --backup-conflicts
        ws_use = self.make_skill(self.ws_skills, "use-bot", "custom user use-bot")
        ordered_override = _common.list_skills()
        self.assertEqual([p.name for p in ordered_override], ["z-builtin", "a-user", "use-bot"])

        rc, out = self.run_link("--saved", "--prune")
        self.assertEqual(rc, 0, out)
        self.assertTrue(_common.same_path(self.target / "use-bot", ws_use))

        # 删除用户覆盖层并删除用户技能 a-user：--saved --prune 应将 use-bot 回退到 system，并清理 a-user
        shutil.rmtree(ws_use)
        shutil.rmtree(ws_a)
        rc, out = self.run_link("--saved", "--prune")
        self.assertEqual(rc, 0, out)
        self.assertTrue(_common.same_path(self.target / "use-bot", sys_use))
        self.assertFalse(os.path.lexists(self.target / "a-user"))

    def test_adopt_respects_system_skills_and_only_writes_to_workspace(self) -> None:
        sys_use = self.make_skill(self.sys_skills, "use-bot", "system use-bot")
        ext_dir = self.repo.parent / "external/skills"
        ext_dir.mkdir(parents=True)
        # 指向 system/skills 的链接不应被当成未入库技能
        _common.link_dir(sys_use, ext_dir / "use-bot")
        rc, out = self.run_link("--agents-none", "--dir", str(ext_dir), "--adopt", "--list")
        self.assertEqual(rc, 0, out)
        self.assertIn("未发现", out)

        # 外部独立同名目录默认跳过（不覆盖内置），加 --force 则收编到 workspace/skills 且不触碰 system/skills
        _common.remove_link(ext_dir / "use-bot")
        self.make_skill(ext_dir, "use-bot", "forked use-bot")
        rc, out = self.run_link("--agents-none", "--dir", str(ext_dir), "--adopt", "use-bot")
        self.assertEqual(rc, 0, out)
        self.assertFalse((self.ws_skills / "use-bot").exists())

        rc, out = self.run_link("--agents-none", "--dir", str(ext_dir), "--adopt", "use-bot", "--force")
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.ws_skills / "use-bot/SKILL.md").is_file())
        self.assertIn("forked use-bot", (self.ws_skills / "use-bot/SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("system use-bot", (self.sys_skills / "use-bot/SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue(_common.same_path(ext_dir / "use-bot", self.ws_skills / "use-bot"))

    def test_two_tier_agents_registry_overlay(self) -> None:
        # 默认仅读取 system/agents.json
        base_reg = _common.load_agents()
        self.assertEqual(set(base_reg), {"claude", "codex"})
        self.assertEqual(base_reg["codex"]["skills_dir"], "~/codex/skills")

        # workspace/agents.json 存在时叠加新项并覆盖同名项
        (self.repo / "workspace/agents.json").write_text(
            json.dumps({
                "agents": {
                    "codex": {"label": "Custom Codex", "skills_dir": "~/custom-codex/skills"},
                    "qoder": {"label": "Qoder", "skills_dir": "~/.qoder/skills"},
                }
            }),
            encoding="utf-8",
        )
        merged = _common.load_agents()
        self.assertEqual(set(merged), {"claude", "codex", "qoder"})
        self.assertEqual(merged["codex"]["skills_dir"], "~/custom-codex/skills")
        self.assertEqual(merged["qoder"]["label"], "Qoder")

    def test_catalog_excludes_system_example_bots_and_indexes_merged_skills(self) -> None:
        # system/bots/example-* 作为静态参考，不应混入 INDEX.md 或搜索结果
        ex = self.sys_bots / "example-ops-expert"
        ex.mkdir(parents=True)
        (ex / "SOUL.md").write_text("# 角色定位：静态示例运维\n## 职责范围\n- 排查 Kubernetes\n", encoding="utf-8")
        (ex / "MEMORY.md").write_text("- [2026-12-01][示例][已验证] Redis 静态示例\n", encoding="utf-8")

        real = self.ws_bots / "my-sre"
        real.mkdir(parents=True)
        (real / "SOUL.md").write_text("# 角色定位：我的运维\n", encoding="utf-8")
        (real / "MEMORY.md").write_text("# 记忆\n", encoding="utf-8")

        self.make_skill(self.sys_skills, "use-bot", "内置调用技能")
        self.make_skill(self.sys_skills, "manage-agents", "内置管理技能")
        self.make_skill(self.ws_skills, "manage-agents", "用户定制管理技能")
        self.make_skill(self.ws_skills, "my-tool", "用户自建技能")

        catalog.update_index(self.repo)
        index_text = (self.repo / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("workspace/bots/my-sre/SOUL.md", index_text)
        self.assertNotIn("example-ops-expert", index_text)
        self.assertNotIn("静态示例运维", index_text)

        self.assertIn("system/skills/use-bot/SKILL.md", index_text)
        self.assertIn("workspace/skills/manage-agents/SKILL.md", index_text)
        self.assertNotIn("system/skills/manage-agents/SKILL.md", index_text)
        self.assertIn("用户定制管理技能", index_text)
        self.assertIn("workspace/skills/my-tool/SKILL.md", index_text)


if __name__ == "__main__":
    unittest.main()
