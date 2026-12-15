import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from coach.store import Journal
from coach.workflow import Classroom
from packages.bridge.bridge import load_checker
from tests.test_core import page, turn


class Workflow(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.j = Journal(self.root / "journal.sqlite")
        self.addCleanup(self.j.db.close)
        self.id = str(uuid4())
        self.j.bind("engineering", page(self.id, turn("test")), "test")
        self.room = Classroom(self.root, self.j)
        checker = load_checker()
        for name in checker.FILES:
            lines = [
                checker.START,
                "| " + " | ".join(checker.REQUIRED) + " |",
                "| --- |",
            ]
            if name == checker.FILES[0]:
                lines += [
                    "| BB-A | example | 已讲 | 待核 | 1 | 待核 | 待核 | 不适用 | BB-A | hook | origin |"
                ]
            (self.root / name).write_text("\n".join(lines + [checker.END]))
        self.ledger = checker.FILES[0]
        self.request = {
            "subject": "engineering",
            "strategy": "fullstack",
            "goal": "review",
            "minutes": 15,
            "items": [{"id": "BB-A", "question": "example"}],
        }
        self.state = self.room.start(
            workspace=self.root, ledger=self.ledger, **self.request
        )
        self.segment = self.state["task"]["segment_id"]

    def close(self, kind="finish"):
        task = self.state["task"]
        receipt = {k: task[k] for k in ("protocol", "task_id", "segment_id")}
        receipt.update(
            kind=kind,
            items=[
                {
                    "id": "BB-A",
                    "outcome": "assisted_pass",
                    "answer": "answer",
                    "hints": ["x"],
                    "gap": "",
                    "next_step": "retest",
                }
            ],
        )
        pages = [
            page(
                self.id,
                turn(
                    "教学结束" if kind == "finish" else "保存断点", json.dumps(receipt)
                ),
                turn("answer"),
                turn(self.state["prompt"]),
            )
        ]
        return self.room.sync(self.segment, pages, True)

    def test_import_once(self):
        self.close()
        self.room = Classroom(self.root, self.j)
        for _ in range(2):
            self.room.import_lesson(self.segment, "2026-12-14", "2026-12-15")
        row = load_checker().read_table(self.root / self.ledger)[0]
        self.assertEqual(row["原评分"], "1")
        self.assertEqual(row["依据"].count("LCB:"), 1)
        self.assertIn("待独立复测", row["验收状态"])

    def test_checkpoint(self):
        self.close("checkpoint")
        with self.assertRaises(ValueError):
            self.room.import_lesson(self.segment, "2026-12-14", "2026-12-15")
        next_state = self.room.start(resume=self.segment, **self.request)
        self.assertNotEqual(next_state["task"]["segment_id"], self.segment)
        self.assertTrue(next_state["task"]["continuity"]["saved"])
        self.assertEqual(
            next_state["task"]["continuity"]["progress"][0]["next_step"], "retest"
        )
        self.assertNotIn("answer", next_state["task"]["continuity"]["progress"][0])
        with self.assertRaises(ValueError):
            self.room.start(resume=self.segment, **self.request)

    def test_recovery(self):
        from datetime import date

        from coach.recovery import bundle, recover

        self.close()
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "copy"
            output = Path(folder) / "restored"
            bundle(self.root, self.root, archive, date(2026, 12, 14))
            recover(archive, output)
            new = Journal(output / "state/journal.sqlite")
            self.addCleanup(new.db.close)
            with self.assertRaises(ValueError):
                new.route("engineering")
            room = Classroom(output / "state", new)
            self.assertEqual(
                Path(room.read(self.segment)["workspace"]),
                (output / "workspace").resolve(),
            )
            room.import_lesson(self.segment, "2026-12-14", "2026-12-15")
            self.assertNotIn("LCB:", (self.root / self.ledger).read_text())
            self.assertIn("LCB:", (output / "workspace" / self.ledger).read_text())

    def test_practice(self):
        from coach import practice

        room = self.root / "room"
        attempt = room / "attempt"
        attempt.mkdir(parents=True)
        path = attempt / "help-one.js"
        path.write_text("first")
        request = practice.pending(room, self.root)[0]
        path.write_text("second")
        with self.assertRaises(ValueError):
            practice.acknowledge(room, self.root, request["id"], "verified")
        request = practice.pending(room, self.root)[0]
        practice.acknowledge(room, self.root, request["id"], "verified")
        self.assertEqual(practice.pending(room, self.root), [])
