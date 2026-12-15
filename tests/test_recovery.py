import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from coach import archive, backup, bootstrap, extensions, recovery, vault
from coach.__main__ import run
from coach.store import Journal
from coach.workflow import Classroom
from tests.test_core import page, turn
from tests.test_vault import SimulatedPrivateRepo


class Recovery(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "workspace"
        self.home = self.root / "home"
        self.snapshot = self.root / "backup"
        self.restore = self.root / "offline"
        self.day = date(2027, 1, 8)
        bootstrap.initialize(self.workspace)
        self.j = Journal(self.home / "journal.sqlite")
        self.addCleanup(self.j.db.close)
        self.thread = str(uuid4())
        self.j.bind("course", page(self.thread, turn("start")), "start")
        self.room = Classroom(self.home, self.j)
        self.lesson = self.room.start(
            subject="course",
            strategy="fullstack",
            goal="example",
            items=[dict(id="X", question="what")],
            minutes=15,
        )
        self.sid = self.lesson["task"]["segment_id"]

    def test_restored_access_and_jobs_inactive(self):
        source = self.root / "hook.py"
        source.write_text("print(123)")
        extensions.register(
            self.home,
            "demo",
            str(source),
            archive.digest(source.read_bytes()),
            "checked",
        )
        with patch.object(backup.Github, "call", SimulatedPrivateRepo()):
            vault.enroll(self.home, self.workspace, "demo/saves", [])
            result = run(
                "close-day",
                dict(
                    workspace=str(self.workspace),
                    reference="one",
                    day=self.day.isoformat(),
                    summary="closed",
                    next_action="review",
                    closed=True,
                ),
                self.home,
            )
        self.assertEqual(result["weekly"]["status"], "recorded")
        recovery.recover(Path(result["snapshot"]), self.restore)
        restored = Journal(self.restore / "state/journal.sqlite")
        self.addCleanup(restored.db.close)
        self.assertFalse(restored.friday(self.day, True, "again"))
        self.assertIsNone(vault.policy(self.restore / "state"))
        self.assertTrue((self.restore / "inactive/outbox" / result["key"]).exists())
        self.assertEqual(
            (self.restore / "inactive/extensions/demo.py.txt").read_bytes(),
            source.read_bytes(),
        )
        self.assertFalse((self.restore / "state/extensions").exists())
        self.assertEqual(vault.process(self.restore / "state"), [])
        with self.assertRaises(ValueError):
            restored.route("course")
        copied = Classroom(self.restore / "state", restored).read(self.sid)
        self.assertEqual(copied["status"], "interrupted")
        self.assertEqual(self.room.read(self.sid)["status"], "prepared")
        self.assertEqual(self.j.route("course"), self.thread)

    def test_unreviewed_changed_hook_is_not_activated_or_copied(self):
        source = self.root / "hook.py"
        source.write_text("print(1)")
        extensions.register(
            self.home,
            "demo",
            str(source),
            archive.digest(source.read_bytes()),
            "checked",
        )
        source.write_text("print(2)")
        recovery.bundle(self.workspace, self.home, self.snapshot, self.day)
        self.assertFalse((self.snapshot / "inactive/extensions/demo.py.txt").exists())

    def test_unexpected_files_missing_database_and_symlink_rejected(self):
        recovery.bundle(self.workspace, self.home, self.snapshot, self.day)
        extra = self.snapshot / "other"
        extra.write_text("unlisted")
        with self.assertRaises(ValueError):
            recovery.recover(self.snapshot, self.restore)
        extra.unlink()
        extra.symlink_to(self.workspace)
        with self.assertRaises(ValueError):
            recovery.recover(self.snapshot, self.restore)
        extra.unlink()
        (self.snapshot / "journal.sqlite").unlink()
        with self.assertRaises(ValueError):
            recovery.recover(self.snapshot, self.restore)
        self.assertFalse(self.restore.exists())

    def test_external_workspace_rejected(self):
        alt = self.root / "other"
        bootstrap.initialize(alt)
        state = self.room.read(self.sid)
        state["workspace"] = str(alt)
        self.room.save(state)
        with self.assertRaises(ValueError):
            recovery.bundle(self.workspace, self.home, self.snapshot, self.day)
        self.assertFalse(self.snapshot.exists())

    def test_draft_and_previous_bundle_version(self):
        practice = self.root / "practice"
        practice.mkdir()
        (practice / "current").write_text("a")
        (practice / "attempt.js").write_text("code")
        (practice / "report.json").write_text("{}")
        recovery.bundle(self.workspace, self.home, self.snapshot, self.day, practice)
        meta = self.snapshot / "bundle.json"
        doc = json.loads(meta.read_bytes())
        self.assertEqual(doc["version"], 2)
        doc["version"] = 1
        meta.write_text(json.dumps(doc))
        recovery.recover(self.snapshot, self.restore)
        self.assertEqual((self.restore / "practice/attempt.js").read_text(), "code")
        self.assertTrue((self.restore / "practice/report.json").exists())

    def test_linked_destination_not_followed(self):
        self.snapshot.symlink_to(self.root / "other")
        with self.assertRaises(ValueError):
            recovery.bundle(self.workspace, self.home, self.snapshot, self.day)
        self.assertFalse((self.root / "other").exists())
