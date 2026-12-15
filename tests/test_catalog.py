import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from coach.__main__ import run
from coach.archive import digest
from tests.test_core import page, turn


class CatalogFlow(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.full = dict(
            course=dict(name="Web", strategy="fullstack", goal="shipping", minutes=110),
            review_limit=10,
            units=[dict(label="project", minutes=50), dict(label="oral", minutes=60)],
        )
        self.exam = dict(
            course=dict(
                name="Exam",
                strategy="exam",
                goal="clear",
                minutes=60,
                deadline="2027-01-15",
                priority_until="2027-01-15",
            ),
            tentative=True,
            start="2027-01-01",
        )
        self.call("register", definition=self.full, evidence="setup")
        self.call("register", definition=self.exam, evidence="setup")

    def call(self, op, **kwargs):
        return run(op, kwargs, self.home)

    def test_empty_workspace(self):
        root = str(self.home / "workspace")
        self.assertFalse(any(self.call("init", path=root).values()))
        result = self.call("audit", workspace=root, today="2027-01-11")
        self.assertEqual(len(result["records"]), 3)
        self.assertFalse(result["algorithm_queue"])
        with self.assertRaises(ValueError):
            self.call("init", path=root)

    def test_catalog_and_rollback(self):
        updated = {**self.full, "review_limit": 5}
        with self.assertRaises(ValueError):
            self.call("register", definition=updated, evidence="guess", revision=1)
        self.call(
            "register",
            definition=updated,
            evidence="new plan",
            revision=1,
            approval="approved",
        )
        with self.assertRaises(ValueError):
            self.call(
                "register",
                definition=updated,
                evidence="new plan",
                revision=1,
                approval="stale",
            )
        result = self.call(
            "restore-course", name="Web", number=1, revision=2, approval="restore"
        )
        self.assertEqual(result["definition"]["review_limit"], 10)
        self.assertEqual(len(self.call("course-history", name="Web")), 3)

    def test_priorities_expire(self):
        plan = self.call("schedule", start="2027-01-11T07:00", minutes=180)
        self.assertEqual([b["direction"] for b in plan["blocks"]], ["Exam", "Web"])
        self.assertIn("暂估", plan["changes"][0]["reason"])
        self.assertEqual(plan["total"], 70)
        after = self.call("schedule", start="2027-01-18T07:00", minutes=180)
        self.assertEqual(after["total"], 170)
        self.assertEqual(after["blocks"][-1]["direction"], "oral")

    def test_priority_waits_for_confirmed_completion(self):
        before = dict(start="2027-01-18T09:30", minutes=180)
        urgent = {
            **self.exam,
            "course": {**self.exam["course"], "priority_until_done": True},
        }

        def change(definition, revision):
            return self.call(
                "register",
                definition=definition,
                revision=revision,
                approval="user decision",
                evidence="sample",
            )

        with self.assertRaises(ValueError):
            change(urgent, 1)
        del urgent["course"]["priority_until"]
        change(urgent, 1)
        pending = self.call("schedule", **before)
        self.assertEqual(pending["blocks"][0]["direction"], "Exam")
        self.assertEqual(pending["total"], 70)
        self.assertIn("已过", pending["changes"][0]["reason"])
        change({**urgent, "course": {**urgent["course"], "done": True}}, 2)
        self.assertEqual(self.call("schedule", **before)["total"], 110)

    def test_limits(self):
        for start in ("2027-01-17T09:00", "2027-01-18T21:00", "2027-01-18T12:00+00:00"):
            self.assertEqual(
                self.call("schedule", start=start, minutes=120)["total"], 0
            )
        self.assertEqual(
            self.call("schedule", start="2027-01-18T19:30", minutes=60)["total"], 30
        )
        self.assertEqual(
            self.call(
                "schedule", start="2027-01-17T19:30", minutes=60, override="today only"
            )["total"],
            60,
        )
        self.assertEqual(
            self.call(
                "schedule",
                start="2027-01-17T19:30",
                minutes=60,
                override="today",
                rest=True,
            )["total"],
            0,
        )

    def test_return_day_direct(self):
        plan = self.call(
            "schedule",
            start="2027-01-11T07:00",
            minutes=120,
            direct="Web",
            return_day=True,
            return_unit="oral",
        )
        self.assertEqual(
            plan["blocks"][0], dict(start="07:00", end="07:45", direction="oral")
        )
        self.assertEqual(plan["total"], 110)

    def test_days_without_dates(self):
        self.call(
            "register",
            request="创建英语教练，目标阅读提升，每天25分钟",
            evidence="request",
        )
        plan = self.call("schedule", start="2026-12-14T07:00", minutes=100, energy=0.5)
        self.assertEqual(plan["total"], 50)
        self.assertEqual(len(plan["changes"]), 3)

    def test_hook(self):
        script = self.home / "demo.py"
        script.write_text(
            'import json,sys\nprint(json.dumps({"feedback":json.load(sys.stdin)["phrase"]}))'
        )
        self.call(
            "register-hook",
            key="review",
            script=str(script),
            expected=digest(script.read_bytes()),
            evidence="operator reviewed",
        )
        definition = dict(
            course=dict(name="English", strategy="exam", goal="read", minutes=10),
            hook="review",
            overrides=dict(lesson="Read aloud"),
        )
        self.call("register", definition=definition, evidence="setup")
        self.assertEqual(
            self.call("hook", course="English", data={"phrase": "good"}),
            {"feedback": "good"},
        )
        script.write_text("raise Exception()")
        with self.assertRaises(ValueError):
            self.call("hook", course="English", data={})

    def test_shared_routing(self):
        ident = str(uuid4())
        self.call("bind", subject="Web", page=page(ident, turn("test")), marker="test")
        self.call(
            "register",
            definition=dict(
                course=dict(name="JS", strategy="fullstack", goal="read", minutes=10),
                route="Web",
                overrides=dict(lesson="custom"),
            ),
            evidence="setup",
        )
        state = self.call(
            "begin",
            course="JS",
            goal="unit",
            minutes=10,
            items=[dict(id="Q1", question="q")],
        )
        self.assertEqual(state["thread"], ident)
        self.assertIn("custom", state["prompt"])
        with self.assertRaises(ValueError):
            self.call("route", subject="Exam")

    def test_generation_does_not_start_class(self):
        self.call("create", request="新增语言教练，目标练口语，每天10分钟")
        self.assertEqual(len(self.call("catalog")), 2)
        self.assertFalse((self.home / "lessons").exists())
        self.assertFalse((self.home / "journal.sqlite").exists())
