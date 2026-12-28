"""验证技能筛选和查看命令的实际文件系统影响。"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _common
import link_skills


class TestSkillSafety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.repo = root / "repo" / "workspace" / "skills"
        self.target = root / "agent" / "skills"
        self.local = root / "local.json"
        self.target.mkdir(parents=True)
        for patch in (
            mock.patch.dict(os.environ, {"HOME": str(root), "USERPROFILE": str(root)}),
            mock.patch.object(_common, "LOCAL_FILE", self.local),
            mock.patch.object(_common, "SKILLS_DIR", self.repo),
            mock.patch.object(link_skills, "SKILLS_DIR", self.repo),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def cli(self, *args):
        return self.run_link("--agents-none", "--dir", str(self.target), *args)

    def run_link(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = link_skills.main(args)
        self.assertEqual(rc, 0, out.getvalue())
        return out.getvalue()

    def skill(self, parent, name):
        path = parent / name
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: demo\n---\n", encoding="utf-8")
        return path

    def test_dsh_detection_uses_private_home_not_shared_skills(self):
        home = Path.home()
        shared = home / ".agents" / "skills"
        shared.mkdir(parents=True)
        self.skill(self.repo, "use-bot")
        self.assertNotIn("DeepSeek Harness", self.run_link("--agents-detected", "--list"))
        (home / ".dsh").mkdir()
        self.assertIn("DeepSeek Harness", self.run_link("--agents-detected", "--list"))
        self.assertFalse((home / ".dsh" / "skills").exists())
        self.run_link("--agents", "dsh")
        self.assertTrue((home / ".dsh" / "skills" / "use-bot" / "SKILL.md").is_file())
        self.assertFalse((shared / "use-bot").exists())

    def test_dsh_saved_selection_refreshes_skills_alongside_codex(self):
        self.skill(self.repo, "use-bot")
        self.run_link("--agents", "codex,dsh", "--save")
        self.assertEqual(_common.load_local()["link_skills"]["agents"], ["codex", "dsh"])
        new = self.skill(self.repo, "manage-agents")
        self.run_link("--saved", "--prune")
        for agent in (".dsh", ".codex"):
            target = Path.home() / agent / "skills"
            self.assertTrue(_common.same_path(target / "manage-agents", new))
        self.run_link("--unlink", "--agents", "dsh")
        self.assertFalse(os.path.lexists(Path.home() / ".dsh" / "skills" / "use-bot"))
        self.assertTrue((Path.home() / ".codex" / "skills" / "use-bot" / "SKILL.md").is_file())

    def test_scoped_unlink_preserves_other_live_and_broken_links(self):
        for name in ("use-bot", "create-bot"):
            self.skill(self.repo, name)
        self.cli()
        stale = self.target / "deleted"
        _common.link_dir(self.repo / "deleted", stale)
        self.assertTrue(_common.is_link(stale))
        self.cli("--unlink", "--skills", "use-bot")
        self.assertFalse(os.path.lexists(self.target / "use-bot"))
        self.assertTrue(_common.same_path(self.target / "create-bot", self.repo / "create-bot"))
        self.assertTrue(_common.is_link(stale))
        self.cli("--unlink")
        self.assertFalse(os.path.lexists(stale))

    def test_link_preserves_broken_target_outside_workspace(self):
        self.skill(self.repo, "demo")
        external = self.repo.parent.parent / "skills" / "demo"
        dst = self.target / "demo"
        _common.link_dir(external, dst)
        self.cli("--skills", "demo")
        self.assertEqual(_common.link_target(dst), _common.path_key(external))

    def test_duplicate_adoption_aborts_before_replacing_any_source(self):
        for index, choice in enumerate(("*", "1,2", None)):
            with self.subTest(choice=choice):
                name = f"demo-{index}"
                first = self.skill(self.target.parent / str(index) / "a" / "skills", name)
                second = self.skill(self.target.parent / str(index) / "b" / "skills",
                                    name if index == 0 else name.upper())
                (first / "only-here").touch()
                args = ["--dir", str(first.parent), "--dir", str(second.parent), "--force", "--adopt"]
                if choice is None:
                    args.extend([str(first), str(second)])
                out = io.StringIO()
                inp = io.StringIO(f"{choice}\ny\n")
                inp.isatty = out.isatty = lambda: True
                with mock.patch.object(sys, "stdin", inp), contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(out):
                    rc = link_skills.main(args)
                self.assertEqual(rc, 2, out.getvalue())
                self.assertIn("重名", out.getvalue())
                self.assertTrue((first / "only-here").is_file())
                self.assertFalse(_common.is_link(first))
                self.assertFalse(_common.is_link(second))
                self.assertFalse(self.repo.exists())
                self.assertFalse(self.local.exists())

    def test_adoption_refuses_nested_directory_links_without_overwriting(self):
        outside = self.target.parent / "outside"
        outside.mkdir()
        (outside / "personal.txt").touch()
        for kind in ("outside", "alias", "loop", "broken", "git"):
            with self.subTest(kind=kind):
                src = self.skill(self.target, kind)
                current = self.skill(self.repo, kind)
                (current / "keep").touch()
                (src / "resources").mkdir()
                (src / "assets").mkdir()
                (src / ".git").mkdir()
                target = {"outside": outside, "alias": src / "assets", "loop": src,
                          "broken": src / "missing", "git": src / ".git"}[kind]
                link = src / "resources" / "nested"
                self.assertIn(_common.link_dir(target, link), ("symlink", "junction"))
                for flags in ([], ["--dry-run"]):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                        rc = link_skills.main(["--dir", str(self.target), "--adopt", kind, "--force", *flags])
                    self.assertNotEqual(rc, 0, out.getvalue())
                    self.assertIn("nested", out.getvalue())
                    self.assertFalse(_common.is_link(src))
                    self.assertTrue(_common.is_link(link))
                    self.assertTrue((current / "keep").is_file())
                    self.assertFalse((current / "resources").exists())
                    self.assertFalse(self.local.exists())

    def test_adoption_refuses_file_link_to_personal_note(self):
        note = self.target.parent / "note.md"
        note.write_text("personal", encoding="utf-8")
        src = self.skill(self.target, "demo")
        try:
            (src / "reference.md").symlink_to(note)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持文件软链接")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = link_skills.main(["--dir", str(self.target), "--adopt", "demo"])
        self.assertNotEqual(rc, 0, out.getvalue())
        self.assertFalse(_common.is_link(src))
        self.assertTrue((src / "reference.md").is_symlink())
        self.assertFalse((self.repo / "demo").exists())
        self.assertFalse(self.local.exists())

    def test_adopt_rejects_linked_workspace_and_skills_roots(self):
        src = self.skill(self.target, "demo")
        external = self.target.parent / "outside"
        external.mkdir()
        for path in (self.repo.parent, self.repo):
            with self.subTest(path=path):
                self.assertIn(_common.link_dir(external, path), ("symlink", "junction"))
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(link_skills.main(["--adopt", str(src)]), 2)
                self.assertFalse(_common.is_link(src))
                self.assertEqual(list(external.iterdir()), [])
                _common.remove_link(path)

    def test_filtered_list_does_not_report_other_skills_as_stale(self):
        for name in ("use-bot", "create-bot"):
            self.skill(self.repo, name)
        self.cli()
        out = self.cli("--list", "--skills", "use-bot")
        self.assertIn("use-bot", out)
        self.assertNotIn("create-bot", out)

    def test_empty_explicit_filter_cannot_unlink_everything(self):
        src = self.skill(self.repo, "use-bot")
        self.cli()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = link_skills.main(["--dir", str(self.target), "--unlink", "--skills", " , "])
        self.assertEqual(rc, 2)
        self.assertTrue(_common.same_path(self.target / "use-bot", src))

    def test_unlink_does_not_treat_a_working_alias_as_a_broken_link(self):
        src = self.skill(self.repo, "use-bot")
        alias = self.target / "custom-name"
        _common.link_dir(src, alias)
        self.cli("--unlink")
        self.assertTrue(_common.same_path(alias, src))

    def test_adopt_list_by_name_filters_without_replacing_the_source(self):
        src = self.skill(self.target, "demo")
        self.skill(self.target, "unrelated")
        out = self.cli("--adopt", "demo", "--list")
        self.assertFalse(_common.is_link(src))
        self.assertFalse(self.repo.exists())
        self.assertIn("demo", out)
        self.assertNotIn("unrelated", out)

    def test_adopt_list_by_path_cannot_overwrite_an_existing_skill(self):
        src = self.skill(self.target, "demo")
        marker = self.skill(self.repo, "demo") / "original.txt"
        marker.write_text("keep", encoding="utf-8")
        self.cli("--adopt", str(src), "--list", "--force", "--saved")
        self.assertTrue(marker.is_file())
        self.assertFalse(_common.is_link(src))
        self.assertFalse(self.local.exists())

    def test_adopt_dry_run_does_not_create_a_missing_skills_directory(self):
        self.skill(self.target, "demo")
        self.cli("--adopt", "demo", "--dry-run")
        self.assertFalse(self.repo.exists())

    def test_empty_dry_run_does_not_replace_saved_preferences(self):
        before = '{"link_skills": {"agents": ["codex"]}}'
        self.local.write_text(before, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = link_skills.main(["--agents-none", "--save", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.local.read_text(encoding="utf-8"), before)

    def uninstall(self, *, dry_run=False, success=True):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = link_skills.uninstall_links(dry_run=dry_run)
        self.assertEqual(result, success, out.getvalue())
        return out.getvalue()

    def test_uninstall_only_owns_created_links_even_without_save(self):
        original = self.skill(self.repo, "manual")
        _common.link_dir(original, self.target / "manual")
        for name in ("demo", "moved", "gone", "alias", "replaced"):
            self.skill(self.repo, name)
        _common.save_local({"other": {"keep": True}})
        self.cli()
        self.cli()
        self.assertNotIn(_common.path_key(self.target / "manual"), _common.load_local()["installed_links"])
        (self.repo / "gone").rename(self.repo / "renamed")
        outside = self.skill(self.target.parent, "outside")
        for name in ("moved", "alias", "replaced"):
            _common.remove_link(self.target / name)
        _common.link_dir(outside, self.target / "moved")
        _common.link_dir(original, self.target / "alias")
        self.skill(self.target, "replaced")
        before = self.local.read_bytes()
        self.assertIn("demo", self.uninstall(dry_run=True))
        self.assertEqual(self.local.read_bytes(), before)
        self.assertTrue(_common.is_link(self.target / "demo"))
        self.uninstall()
        self.uninstall()
        self.assertEqual(_common.load_local(), {"other": {"keep": True}})
        self.assertFalse(os.path.lexists(self.target / "gone"))
        self.assertFalse(os.path.lexists(self.target / "demo"))
        self.assertTrue(_common.same_path(self.target / "manual", original))
        self.assertTrue(_common.same_path(self.target / "alias", original))
        self.assertTrue(_common.same_path(self.target / "moved", outside))
        self.assertTrue((self.target / "replaced" / "SKILL.md").is_file())

    def test_prune_and_unlink_drop_install_records(self):
        for name in ("keep", "drop", "stale"):
            self.skill(self.repo, name)
        self.cli("--save")
        (self.repo / "stale").rename(self.repo / "_hidden")
        self.run_link("--saved", "--prune")
        self.cli("--unlink", "--skills", "drop")
        self.assertEqual(_common.load_local()["installed_links"], [_common.path_key(self.target / "keep")])
        self.assertIn("link_skills", _common.load_local())
        self.uninstall()
        self.assertEqual(_common.load_local(), {})

    def test_uninstall_restores_conflicts_and_keeps_occupied_backup_for_retry(self):
        for name in ("demo", "occupied"):
            self.skill(self.repo, name)
            (self.skill(self.target, name) / "local").touch()
        self.cli("--backup-conflicts", "--save")
        _common.remove_link(self.target / "occupied")
        (self.target / "occupied").mkdir()
        self.uninstall(success=False)
        self.assertTrue((self.target / "demo" / "local").is_file())
        backup = _common.find_backup(_common.load_local(), self.target / "occupied")
        self.assertTrue((Path(backup["backup"]) / "local").is_file())
        (self.target / "occupied").rmdir()
        self.uninstall()
        self.assertTrue((self.target / "occupied" / "local").is_file())
        self.assertEqual(_common.load_local(), {})

    def test_uninstall_adopted_skill_keeps_archive_and_original_git_backup(self):
        source = self.skill(self.target, "demo")
        (source / ".git").mkdir()
        out = self.cli("--adopt", "demo")
        self.assertIn("sync.py --push --scope skills -n", out)
        self.assertIn("sync.py --push --scope skills -m", out)
        self.assertTrue(_common.is_link(source))
        self.uninstall()
        self.assertFalse(os.path.lexists(source))
        self.assertTrue((self.repo / "demo" / "SKILL.md").is_file())
        self.assertTrue((_common.backup_dir_for(self.target) / "demo" / ".git").is_dir())

    def test_uninstall_rejects_invalid_or_missing_backup_without_removing_link(self):
        source = self.skill(self.repo, "demo")
        dst = self.skill(self.target, "demo")
        self.cli("--backup-conflicts")
        data = _common.load_local()
        record = _common.find_backup(data, dst)
        backup = Path(record["backup"])
        backup.rename(backup.with_name("unrelated"))
        self.uninstall(success=False)
        self.assertTrue(_common.same_path(dst, source))
        self.assertEqual(_common.load_local(), data)
        record["backup"] = str(backup.with_name("unrelated"))
        _common.save_local(data)
        with self.assertRaises(_common.ConfigError):
            self.uninstall()
        self.assertTrue(_common.same_path(dst, source))
        self.assertTrue(backup.with_name("unrelated").is_dir())

    def test_uninstall_leaves_unrecorded_links_in_saved_directories(self):
        source = self.skill(self.repo, "demo")
        dst = self.target / "demo"
        _common.link_dir(source, dst)
        _common.save_local({"link_skills": {"dirs": [str(self.target)]}})
        self.uninstall()
        self.assertTrue(_common.same_path(dst, source))
        self.assertEqual(_common.load_local(), {})

    def test_uninstall_does_not_remove_unrecorded_link_even_with_backup(self):
        source = self.skill(self.repo, "demo")
        dst = self.skill(self.target, "demo")
        (dst / "local").touch()
        self.cli("--backup-conflicts")
        data = _common.load_local()
        data.pop("installed_links")
        _common.save_local(data)
        self.uninstall(success=False)
        self.assertTrue(_common.same_path(dst, source))
        self.assertEqual(_common.load_local(), data)
