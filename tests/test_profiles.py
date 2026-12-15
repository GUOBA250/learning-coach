from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from coach import bootstrap, profiles, recovery
from coach.__main__ import run


class Profiles(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.legacy = self.root / "skills"
        self.home = self.root / "user"
        for skill in (*profiles.SKILLS, "other"):
            directory = self.legacy / skill / "profiles"
            directory.mkdir(parents=True)
            for name in ("owner.md", "TEMPLATE.md", "example.md", "code.py"):
                (directory / name).write_text(skill + " example")
        self.source = self.legacy / "learning-coach/profiles/owner.md"
        self.first = self.home / "profiles/learning-coach/owner.md"

    def preview(self):
        return run("profile-preview", dict(source=self.legacy), self.home)

    def apply_profiles(self, plan):
        return run(
            "profile-import",
            dict(source=self.legacy, expected=plan["token"]),
            self.home,
        )

    def test_isolated_restore(self):
        view = self.preview()
        self.assertEqual(len(view["files"]), 2)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.apply_profiles(view)["copied"], 2)
        self.assertEqual(self.apply_profiles(view)["copied"], 0)
        self.assertEqual(self.first.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.first.stat().st_mode & 0o777, 0o600)
        workspace = self.root / "workspace"
        bootstrap.initialize(workspace)
        target = self.root / "backup"
        offline = self.root / "offline"
        recovery.bundle(workspace, self.home, target, date(2027, 1, 5))
        self.assertEqual(recovery.verify(target)["version"], 3)
        recovery.recover(target, offline)
        self.assertEqual(
            run("profile-list", {}, self.home),
            run("profile-list", {}, offline / "state"),
        )
        self.assertEqual(len(run("profile-list", {}, self.home)), 2)

    def test_conflict_does_not_replace_personal_file(self):
        preview = self.preview()
        self.first.parent.mkdir(parents=True)
        self.first.write_text("private owner update")
        with self.assertRaises(ValueError):
            self.apply_profiles(preview)
        self.assertEqual(self.first.read_text(), "private owner update")
        self.assertEqual(len(profiles.list_profiles(self.home)), 1)

    def test_stale_legacy_snapshot_and_link(self):
        view = self.preview()
        self.source.write_text("new")
        with self.assertRaises(ValueError):
            self.apply_profiles(view)
        self.source.unlink()
        self.source.symlink_to(self.source.parent / "TEMPLATE.md")
        with self.assertRaises(ValueError):
            self.preview()
        self.assertFalse(self.home.exists())
