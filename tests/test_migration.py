import json
import tempfile
from datetime import date
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from coach import archive, bootstrap, evidence, migration, recovery
from coach.__main__ import run
from packages.bridge.bridge import Bridge, load_checker


class Transition(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "workspace"
        self.before = self.base / "before"
        self.home = self.base / "state"
        self.target = self.base / "proof"
        self.day = date(2027, 1, 8)
        self.ledger = load_checker().FILES[0]
        bootstrap.initialize(self.root)
        evidence.introduce(
            self.root, "2027-01-04", self.ledger, "A", "source title", "book"
        )
        (self.root / "AGENTS.md").write_text("baseline")
        archive.snapshot(self.root, self.before, self.day)
        self.args = dict(
            workspace=self.root, baseline=self.before, day=self.day.isoformat()
        )

    def update(self):
        event = dict(
            day="2027-01-06",
            ledger=self.ledger,
            id="A",
            score=1,
            source="fixture",
            question="example",
            phase="first_practice",
            answer="private response",
            reference="one",
            judgement="limited",
            gap="scope",
        )
        preview = evidence.preview(self.root, event)
        return evidence.commit(self.root, event, preview["row_hash"])

    def inspect(self):
        return run("migration-diff", self.args, self.home)

    def rehearse(self, report):
        return run(
            "migration-rehearse",
            dict(**self.args, target=self.target, expected=report["token"]),
            self.home,
        )

    def check(self, report):
        return run(
            "migration-check",
            dict(workspace=self.root, rehearsal=self.target, expected=report["token"]),
            self.home,
        )

    def test_deltas_without_raw_answers(self):
        initial = self.inspect()
        self.assertFalse(initial["records"]["changed"])
        doc = self.update()
        evidence.introduce(
            self.root, "2027-01-07", self.ledger, "B", "other title", "book"
        )
        current = self.inspect()
        self.assertNotEqual(current["token"], initial["token"])
        self.assertEqual(
            current["records"]["added"], [{"ledger": self.ledger, "id": "B"}]
        )
        self.assertIn("依据", current["records"]["changed"][0]["fields"])
        self.assertNotIn("private response", str(current))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.rehearse(initial)
        sealed = self.rehearse(current)
        self.assertEqual(sealed["counts"][self.ledger], 2)
        self.assertEqual(self.check(current)["status"], "workspace_unchanged")
        self.assertEqual(list(evidence.events(self.target / "trial/workspace")), [doc])
        evidence.snapshot(self.root, "2027-01-08", "later", "extra", "check")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.check(current)
        self.assertTrue((self.root / "学习进度快照-2027-01-08.md").exists())

    def test_disappearance_blocks_switch(self):
        (self.root / "AGENTS.md").unlink()
        report = self.inspect()
        self.assertIn("missing_records_or_files", report["barriers"])
        with self.assertRaises(ValueError):
            self.rehearse(report)
        self.assertFalse(self.target.exists())

    def test_legacy_and_prepared_answer(self):
        with (
            patch("coach.evidence.atomic_write", side_effect=OSError("lost power")),
            self.assertRaises(OSError),
        ):
            self.update()
        self.assertIn("incomplete_answer", self.inspect()["barriers"])
        self.update()
        task = dict(
            schema_version=1,
            phase="teaching",
            task_id=str(uuid4()),
            conversation_id=str(uuid4()),
        )
        bridge = Bridge(self.root)
        bridge.state.write_text(json.dumps(task))
        self.assertIn("unfinished_legacy_lesson", self.inspect()["barriers"])
        task["phase"] = "resumed"
        bridge.state.write_text(json.dumps(task))
        result = self.rehearse(self.inspect())
        self.assertEqual(result["status"], "rehearsed")
        new = Bridge(self.target / "trial/workspace")
        self.assertIsNone(new.current()["conversation_id"])
        self.assertIn(task["conversation_id"], new.binding()["retired_conversations"])
        self.assertEqual(bridge.current(), task)

    def test_new_writes_during_recovery_are_never_undone(self):
        report = self.inspect()
        recover = recovery.recover

        def concurrent(*args):
            result = recover(*args)
            self.update()
            return result

        with (
            patch.object(migration.recovery, "recover", concurrent),
            self.assertRaisesRegex(ValueError, "new records"),
        ):
            self.rehearse(report)
        self.assertFalse(self.target.exists())
        self.assertEqual(len(list(evidence.events(self.root))), 1)

    def test_corrupted_checkpoint_or_receipt(self):
        report = self.inspect()
        self.rehearse(report)
        receipt = self.target / "receipt.json"
        original = receipt.read_bytes()
        receipt.write_text(json.dumps({**json.loads(original), "token": "other"}))
        with self.assertRaisesRegex(ValueError, "receipt"):
            self.check(report)
        receipt.write_bytes(original)
        (self.target / "bundle/workspace/AGENTS.md").write_text("unapproved")
        with self.assertRaises(ValueError):
            self.check(report)
        self.assertEqual((self.root / "AGENTS.md").read_text(), "baseline")

    def test_missing_event_pointer_and_symlink(self):
        doc = self.update()
        path = self.root / self.ledger
        path.write_text(path.read_text().replace(doc["marker"], "lost"))
        with self.assertRaisesRegex(ValueError, "pointer"):
            self.inspect()
        link = self.base / "link"
        link.symlink_to(self.before)
        self.args["baseline"] = link
        with self.assertRaises(ValueError):
            self.inspect()

    def test_course_and_journal_change_after_snapshot(self):
        run(
            "register",
            dict(request="创建英语教练，目标阅读，每天20分钟", evidence="test"),
            self.home,
        )
        run("inbox", {}, self.home)
        report = self.inspect()
        self.rehearse(report)
        self.assertEqual(self.check(report)["status"], "workspace_unchanged")
        run(
            "remember",
            dict(
                scope="subject",
                subject="English",
                name="unit",
                value="chapter",
                source="teacher",
                verified="2027-01-08",
                confidence=0.8,
            ),
            self.home,
        )
        with self.assertRaisesRegex(ValueError, "course data"):
            self.check(report)
        self.target = self.base / "second"
        self.rehearse(report)
        run(
            "register",
            dict(request="创建写作教练，目标短篇，每天10分钟", evidence="test"),
            self.home,
        )
        with self.assertRaisesRegex(ValueError, "course data"):
            self.check(report)

    def test_practice_included_and_reopened_without_manual_paths(self):
        session = run(
            "prepare-practice",
            dict(mode="independent", exercise="Once", reference="one"),
            self.home,
        )
        path = self.home / "practice-room/Once" / session["attempt"] / "draft.js"
        path.write_text("new draft")
        view = run("practice-view", {}, self.home)
        report = self.inspect()
        self.rehearse(report)
        self.check(report)
        restored = self.target / "trial" / "state"
        self.assertEqual(run("practice-view", {}, restored), view)
        path.write_text("other")
        with self.assertRaisesRegex(ValueError, "course data"):
            self.check(report)
        self.assertEqual(run("practice-view", {}, restored), view)
