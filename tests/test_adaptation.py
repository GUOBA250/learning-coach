import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from coach import (
    adaptation,
    bootstrap,
    continuity,
    evidence,
    improvements,
    retrospective,
)
from coach.catalog import Definition
from coach.store import Journal
from coach.workflow import Classroom
from packages.bridge.bridge import load_checker
from tests.test_core import page, turn


class Adjustment(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.workspace = self.root / "ws"
        bootstrap.initialize(self.workspace)
        self.ledger = load_checker().FILES[0]
        self.home = self.root / "home"
        self.j = Journal(self.home / "journal.sqlite")
        self.addCleanup(self.j.db.close)
        self.thread = str(uuid4())
        self.j.bind("course", page(self.thread, turn("start")), "start")
        self.room = Classroom(self.home, self.j)

    def prepare(self, mode="teach", **extra):
        self.state = self.room.start(
            subject="course",
            goal="new",
            items=[dict(id="A", question="why")],
            strategy="fullstack",
            mode=mode,
            minutes=15,
            **extra,
        )
        self.sid = self.state["task"]["segment_id"]
        self.students = [turn("answer " + str(index)) for index in range(4)]
        self.room.sync(
            self.sid,
            [page(self.thread, *reversed(self.students), turn(self.state["prompt"]))],
        )

    def mark(self, i, outcome, **extra):
        data = dict(
            room=self.room,
            segment_id=self.sid,
            turn_id=self.students[i]["id"],
            item="A",
            outcome=outcome,
            remaining=15 - i,
            gap="stuck",
        )
        return adaptation.observe(**{**data, **extra})["decision"]["action"]

    def test_same_example_not_repeated_forever(self):
        self.prepare()
        self.assertEqual(self.mark(0, "gap"), "prerequisite")
        self.assertEqual(self.mark(1, "unchanged"), "change_example")
        self.assertEqual(self.mark(2, "unchanged"), "handoff_gap")
        self.assertEqual(self.mark(2, "unchanged"), "handoff_gap")
        self.assertEqual(len(self.room.read(self.sid)["observations"]), 3)
        self.assertEqual(
            len(
                improvements.monitor(self.home, self.workspace, "2027-01-08")["stalled"]
            ),
            1,
        )
        with self.assertRaises(ValueError):
            self.mark(2, "improved")

    def test_hints_and_transfer(self):
        self.prepare(support={"hint_rounds": 1})
        self.assertEqual(self.mark(0, "gap", assisted=True), "fade_support")
        self.assertEqual(self.mark(1, "improved"), "return_to_question")
        self.assertEqual(self.mark(2, "gap", fatigued=True), "pause")
        self.assertEqual(self.mark(3, "gap", remaining=2), "pause")
        self.assertFalse(list(evidence.events(self.workspace)))

    def test_unverified_and_out_of_order(self):
        self.prepare()
        self.mark(1, "gap")
        with self.assertRaises(ValueError):
            self.mark(0, "gap")
        with self.assertRaises(ValueError):
            self.mark(2, "gap", turn_id="not observed")
        with self.assertRaises(ValueError):
            self.mark(2, "gap", remaining=15)

    def test_independent_stays_closed(self):
        self.prepare(mode="independent")
        self.assertEqual(self.mark(0, "gap"), "record_only")
        with self.assertRaises(ValueError):
            self.mark(1, "gap", assisted=True)
        self.assertNotIn("例子", self.state["task"]["policy"])

    def test_course_specific_limits(self):
        definition = dict(
            course=dict(name="course", strategy="exam", minutes=20, goal="pass"),
            support=dict(stalled_rounds=3),
        )
        entry = Definition.parse(definition)
        self.assertEqual(entry.prepare("topic", 10, [])["support"]["stalled_rounds"], 3)
        with self.assertRaises(ValueError):
            entry.prepare("topic", 10, [], support=dict(stalled_rounds=1))
        with self.assertRaises(ValueError):
            Definition.parse(dict(definition, support=dict(hint_rounds=0)))

    def grade(self, n, phase, score, day):
        event = dict(
            day=day,
            id="A",
            ledger=self.ledger,
            phase=phase,
            reference=str(n),
            source="raw",
            question="why",
            answer="mine",
            score=score,
            gap="missed step" if score < 2 else "",
            judgement="checked",
        )
        return evidence.commit(
            self.workspace, event, evidence.preview(self.workspace, event)["row_hash"]
        )

    def repeated_gap(self):
        evidence.introduce(
            self.workspace, "2027-01-04", self.ledger, "A", "topic", "book"
        )
        self.grade(1, "first_practice", 1, "2027-01-04")
        self.grade(2, "independent", 0, "2027-01-05")
        return evidence.review_lesson(
            self.room, self.workspace, "course", self.ledger, 15, "review"
        )

    def follow(self):
        return improvements.monitor(self.home, self.workspace, "2027-01-08")["trials"][
            0
        ]

    def test_later_answer_required(self):
        state = self.repeated_gap()
        self.assertIn("另一组具体数据", state["prompt"])
        self.assertEqual(self.follow()["outcome"], "awaiting_import")
        task = state["task"]
        self.assertNotIn("baseline", task)
        receipt = dict(
            task_id=task["task_id"],
            segment_id=task["segment_id"],
            protocol=2,
            kind="finish",
            items=[
                dict(
                    id="A",
                    outcome="explained",
                    answer="",
                    hints=[],
                    gap="",
                    next_step="verify",
                )
            ],
        )
        self.room.sync(
            task["segment_id"],
            [
                page(
                    self.thread,
                    turn("教学结束", json.dumps(receipt)),
                    turn(state["prompt"]),
                )
            ],
            True,
        )
        self.room.import_lesson(task["segment_id"], "2027-01-06", "2027-01-07")
        self.assertEqual(self.follow()["outcome"], "pending")
        self.assertEqual(
            load_checker().read_table(self.workspace / self.ledger)[0]["原评分"], "0"
        )
        with self.assertRaises(ValueError):
            self.grade(3, "independent", 2, "2027-01-06")
        self.grade(4, "independent", 2, "2027-01-07")
        self.assertEqual(self.follow()["outcome"], "passed")
        self.assertEqual(self.follow()["reference"], "4")
        summary = retrospective.weekly(self.home, self.j, self.workspace, "2027-01-08")
        self.assertIn("调整后独立复测", summary["report"])
        self.assertFalse(summary["summary"]["signals"])

    def test_withdraw_does_not_consume_gap(self):
        state = self.repeated_gap()
        continuity.cancel(self.room, state["task"]["segment_id"], "deferred")
        self.assertEqual(self.follow()["outcome"], "withdrawn")
        self.assertEqual(evidence.pending(self.workspace)[0]["reference"], "2")
