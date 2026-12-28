"""下载后按本机偏好补链，只清理已删除技能的原链接。"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _common
import link_skills


class TestSavedPrune(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.repo = root / "repo" / "workspace" / "skills"
        self.target = root / "agent" / "skills"
        self.local = root / "local.json"
        self.repo.mkdir(parents=True)
        self.target.mkdir(parents=True)
        for patch in (
            mock.patch.object(_common, "LOCAL_FILE", self.local),
            mock.patch.object(_common, "SKILLS_DIR", self.repo),
            mock.patch.object(link_skills, "SKILLS_DIR", self.repo),
            mock.patch.object(link_skills, "load_agents", return_value={}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.save()

    def save(self, *skills):
        _common.save_local({"link_skills": {"dirs": [str(self.target)], "skills": list(skills)}})

    def skill(self, name):
        src = self.repo / name
        src.mkdir()
        (src / "SKILL.md").write_text(name, encoding="utf-8")
        return src

    def link(self, name, source=None):
        dst = self.target / name
        result = _common.link_dir(source or self.repo / name, dst)
        self.assertIn(result, ("symlink", "junction"))
        return dst

    def run_prune(self, *args, expected=0, tty=False):
        out = io.StringIO()
        out.isatty = lambda: tty
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(sys, "stdin", isatty=lambda: tty):
            rc = link_skills.main(["--saved", "--prune", *args])
        self.assertEqual(rc, expected, out.getvalue())
        return out.getvalue()

    def test_prune_only_removed_skills_and_link_new_ones(self):
        keep = self.link("keep", self.skill("keep"))
        new = self.skill("new")
        gone = self.link("gone")
        outside = self.link("outside", self.target.parent / "missing")
        alias = self.link("alias", self.repo / "gone")
        local_skill = self.target / "local"
        local_skill.mkdir()
        backup = self.target.parent / "backup"
        backup.mkdir()
        config = _common.load_local()
        _common.add_backup(config, gone, backup)
        _common.save_local(config)
        before = self.local.read_bytes()

        self.assertIn("gone", self.run_prune("--dry-run"))
        self.assertEqual(self.local.read_bytes(), before)
        self.assertTrue(_common.is_link(gone))
        self.assertFalse((self.target / "new").exists())
        self.run_prune()
        self.assertFalse(os.path.lexists(gone))
        self.assertTrue(_common.same_path(self.target / "new", new))
        self.assertTrue(_common.same_path(keep, self.repo / "keep"))
        self.assertTrue(_common.is_link(outside))
        self.assertTrue(_common.is_link(alias))
        self.assertTrue(local_skill.is_dir())
        self.assertTrue(backup.is_dir())
        self.assertEqual(_common.load_local(), {
            **json.loads(before), "installed_links": [_common.path_key(self.target / "new")],
        })

    def test_saved_prune_preserves_links_outside_workspace(self):
        self.skill("demo")
        external = self.repo.parent.parent / "skills" / "demo"
        dst = self.link("demo", external)
        self.run_prune()
        self.assertEqual(_common.link_target(dst), _common.path_key(external))

    def test_saved_filter_can_include_deleted_skills_without_expanding_scope(self):
        self.save("allowed", "gone")
        gone = self.link("gone")
        other = self.link("other")
        self.skill("allowed")
        self.skill("unselected")
        self.run_prune()
        self.assertFalse(os.path.lexists(gone))
        self.assertTrue(_common.is_link(other))
        self.assertTrue((self.target / "allowed").is_dir())
        self.assertFalse((self.target / "unselected").exists())

    def test_all_selected_skills_deleted_does_not_link_everything(self):
        self.save("gone")
        gone = self.link("gone")
        self.skill("unselected")
        self.run_prune()
        self.assertFalse(os.path.lexists(gone))
        self.assertFalse((self.target / "unselected").exists())

    def test_conflicts_preserved_even_in_terminal(self):
        self.skill("local")
        self.skill("alias")
        local = self.target / "local"
        local.mkdir()
        alias = self.link("alias", self.repo / "gone")
        with mock.patch.object(link_skills, "confirm", side_effect=AssertionError("unexpected prompt")):
            self.run_prune(tty=True)
        self.assertFalse(_common.is_link(local))
        self.assertTrue(_common.is_link(alias))
        self.assertFalse(alias.exists())

    def test_prune_requires_saved_preferences(self):
        _common.save_local({})
        self.skill("available")
        self.run_prune(expected=2)

    def test_invalid_saved_filter_cannot_expand_to_all(self):
        gone = self.link("gone")
        self.skill("available")
        for skills in ("gone", [","], [" "], [None]):
            with self.subTest(skills=skills):
                _common.save_local({"link_skills": {"dirs": [str(self.target)], "skills": skills}})
                self.run_prune(expected=2)
                self.assertTrue(_common.is_link(gone))
                self.assertFalse((self.target / "available").exists())

    def test_skip_if_source_reappears_after_planning(self):
        gone = self.link("gone")
        actions = link_skills.plan_actions([("test", self.target)], [], False, prune=[])
        self.assertEqual([act for act, *_ in actions], ["prune"])
        src = self.skill("gone")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(link_skills.execute(actions))
        self.assertTrue(_common.same_path(gone, src))

    def test_prune_rejects_incompatible_actions(self):
        for flag in ("--unlink", "--adopt", "--backup-conflicts"):
            with self.subTest(flag=flag):
                self.run_prune(flag, expected=2)
