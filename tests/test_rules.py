import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from coach.__main__ import run
from packages.bridge.bridge import load_checker
from tests.test_core import page, turn


class Rules(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "state"
        self.day = "2027-02-01"
        self.call(
            "register",
            definition=dict(
                course=dict(name="A", strategy="fullstack", goal="learn", minutes=120)
            ),
            evidence="initial",
        )
        self.fact = dict(
            scope="global",
            subject="*",
            name="周末全休",
            value="weekend off",
            verified=self.day,
            source="explicit instruction",
            locked=True,
            confidence=1,
        )

    def call(self, op, **data):
        return run(op, data, self.home)

    def propose(self, name, value, **extra):
        return self.call(
            "propose-rule",
            **dict(
                {"name": name, "value": value, "day": self.day, "reason": "requested"},
                **extra,
            ),
        )

    def decide(self, entry, yes=True):
        return self.call(
            "decide-rule",
            name=entry["key"],
            proposal=entry["id"],
            accepted=yes,
            decision="recorded user reply",
        )

    def test_locked_alias(self):
        self.call("remember", **self.fact)
        for alternate in (
            "周末安排",
            "双休日休息",
            "Calendar.Days",
            "Weekｅnd-rest",
            "weekdays",
            "学习 日",
        ):
            with self.assertRaises(ValueError):
                self.call(
                    "remember",
                    **dict(
                        self.fact,
                        name=alternate,
                        locked=False,
                        source="auto",
                        value="study",
                    ),
                )
        self.call(
            "remember",
            **dict(
                self.fact, name="周末", approval="confirmed by user", value="temporary"
            ),
        )
        current = self.call("recall", subject="A", today=self.day)
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["value"], "temporary")
        self.assertEqual(
            len(self.call("memory-history", subject="*", name="weekdays")), 2
        )

    def test_proposal_does_not_change_schedule(self):
        initial = self.propose("周末安排", [0, 1, 2, 3, 4])
        self.assertEqual(self.call("rules", day=self.day), {})
        self.decide(initial)
        change = self.propose("weekend", [0, 1, 2, 3, 4, 5])

        def weekend(**extra):
            return self.call(
                "schedule",
                start="2027-02-06T10:00",
                weekdays=list(range(7)),
                minutes=30,
                **extra,
            )

        self.assertEqual(weekend()["total"], 0)
        self.decide(change, False)
        self.assertEqual(weekend()["total"], 0)
        self.assertEqual(weekend(override="one weekend only")["total"], 30)
        self.assertEqual(weekend()["total"], 0)
        with self.assertRaises(ValueError):
            self.decide(change)
        self.assertEqual(len(self.call("rule-history", name="双休")), 2)

    def test_pending_stale_and_expiring(self):
        self.decide(self.propose("每日截止", "20:00"))
        stale = self.propose("cutoff", "19:30")
        change = self.propose(
            "学习截止时间", "18:00", day="2027-02-03", expires="2027-02-05"
        )
        self.decide(change)
        with self.assertRaises(ValueError):
            self.decide(stale)
        self.assertEqual(self.call("rules", day=self.day)["stop"], "20:00")
        self.assertEqual(self.call("rules", day="2027-02-03")["stop"], "18:00")
        self.assertEqual(self.call("rules", day="2027-02-08")["stop"], "20:00")
        self.assertFalse(
            self.call("schedule", start="2027-02-03T18:05", stop="21:00", minutes=60)[
                "blocks"
            ]
        )

    def test_typed_budget_and_no_script_as_policy(self):
        self.decide(self.propose("每日预算", 60))
        self.call(
            "log-activity",
            course="A",
            unit="A",
            reference="a",
            started=self.day + "T09:00",
            ended=self.day + "T09:55",
            complete=False,
            evidence="read",
            excluded=dict(rest=5),
        )
        self.assertEqual(
            self.call("schedule", start=self.day + "T10:00", minutes=110)["total"], 10
        )
        for name, value in (
            ("weekdays", [0, 0]),
            ("stop", "25:00"),
            ("daily_minutes", -5),
            ("hook", "path"),
        ):
            with self.assertRaises(ValueError):
                self.propose(name, value)
        with self.assertRaises(ValueError):
            self.call("schedule", start=self.day + "T10:00", minutes=120, records=[])

    def test_verified_context_for_registered_lesson(self):
        first = self.call(
            "remember",
            scope="subject",
            subject="B",
            name="example",
            value="private context",
            verified=self.day,
            source="observation",
            confidence=0.8,
        )
        trial = self.call(
            "share-method",
            source_id=first,
            target="A",
            method="use a simple diagram",
            relation="same abstract process",
            evidence="verified example",
            day=self.day,
        )
        route = str(uuid4())
        self.call(
            "bind", subject="A", page=page(route, turn("marker")), marker="marker"
        )
        options = dict(
            course="A",
            goal="example",
            minutes=12,
            items=[dict(id="A-1", question="why")],
        )
        with self.assertRaises(ValueError):
            self.call("begin", **options, context=dict(day=self.day, ids=[first]))
        with self.assertRaises(ValueError):
            self.call(
                "begin",
                **options,
                mode="independent",
                context=dict(day=self.day, trials=[trial]),
            )
        result = self.call(
            "begin", **options, context=dict(day=self.day, trials=[trial])
        )
        self.assertNotIn("private context", result["prompt"])
        self.assertIn("simple diagram", result["prompt"])

    def test_topic_pointer_updates_without_score_inference(self):
        ws = self.root / "workspace"
        self.call("init", path=str(ws))
        ledger = load_checker().FILES[0]
        self.call(
            "introduce",
            workspace=str(ws),
            day=self.day,
            ledger=ledger,
            ident="A1",
            title="demo",
            source="book",
        )
        event = dict(
            id="A1",
            day=self.day,
            ledger=ledger,
            phase="first_practice",
            reference="one",
            question="question",
            source="written attempt",
            answer="private answer",
            score=1,
            judgement="gap",
            gap="ordering",
        )

        def record(entry):
            preview = self.call("answer-preview", workspace=str(ws), event=entry)
            data = dict(workspace=str(ws), event=entry, expected=preview["row_hash"])
            self.call("answer-record", **data)
            self.call("answer-record", **data)

        record(event)
        pointers = self.call("recall", subject="A", today=self.day)
        self.assertEqual(len(pointers), 1)
        self.assertIn("ordering", pointers[0]["value"])
        self.assertNotIn("private answer", json.dumps(pointers))
        with self.assertRaises(ValueError):
            self.call(
                "share-method",
                source_id=pointers[0]["id"],
                target="B",
                method="infer skill",
                relation="none",
                evidence="no",
                day=self.day,
            )
        record(
            dict(
                event,
                reference="two",
                day="2027-02-02",
                phase="independent",
                score=2,
                gap="",
            )
        )
        latest = self.call("recall", subject="A", today="2027-02-02")
        self.assertNotIn("ordering", latest[0]["value"])
        self.assertFalse(self.call("recall", subject="A", today="2027-04-01"))
        self.assertEqual(
            len(self.call("memory-history", subject="A", name=latest[0]["name"])), 2
        )

    def test_no_sensitive_profile_to_teacher(self):
        with self.assertRaises(ValueError):
            self.call(
                "prepare",
                subject="A",
                goal="example",
                minutes=12,
                items=[dict(id="A-1", question="why")],
                strategy="fullstack",
                profile=["demo@example.org"],
            )
