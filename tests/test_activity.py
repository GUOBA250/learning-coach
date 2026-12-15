from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from coach.__main__ import run


class Workload(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.definition = dict(
            course=dict(name="A", strategy="fullstack", minutes=120, goal="goal"),
            units=[dict(label="code", minutes=60), dict(label="oral", minutes=60)],
            review_limit=15,
        )
        self.call("register", definition=self.definition, evidence="setup")
        self.record = dict(
            course="A",
            unit="oral",
            reference="today",
            started="2027-01-11T09:00",
            ended="2027-01-11T09:40",
            complete=False,
            evidence="verified",
            excluded={"rest": 5, "waiting": 10, "maintenance": 5},
            planned=30,
        )

    def call(self, op, **opts):
        return run(op, opts, self.home)

    def plan(self, **opts):
        return self.call(
            "schedule", **dict({"start": "2027-01-11T10:00", "minutes": 120}, **opts)
        )

    def test_common_state_and_no_double_count(self):
        self.call("log-activity", **self.record)
        self.call("log-activity", **self.record)
        result = self.plan(return_unit="oral")
        self.assertEqual(
            result["blocks"],
            [
                dict(start="10:00", end="10:25", direction="oral"),
                dict(start="10:25", end="11:25", direction="code"),
                dict(start="11:25", end="11:40", direction="oral"),
            ],
        )
        self.assertEqual(result["total"], 100)
        self.assertEqual(
            self.plan(direct="A", return_unit="oral")["blocks"], result["blocks"]
        )
        totals = self.call("activity-summary", first="2027-01-11", last="2027-01-11")
        self.assertEqual(totals["minutes"], 20)
        self.assertEqual(totals["records"], 1)
        self.assertEqual(totals["excluded"]["waiting"], 10)
        self.assertFalse((self.home / "journal.sqlite").exists())

    def test_complete_early_and_cancel(self):
        self.call("log-activity", **dict(self.record, complete=True))
        plan = self.plan(start="2027-01-11T09:10")
        self.assertEqual(
            plan["blocks"], [dict(start="09:40", end="10:40", direction="code")]
        )
        self.assertTrue(
            self.call("void-activity", reference="today", reason="incorrect")
        )
        self.assertFalse(
            self.call("void-activity", reference="today", reason="incorrect")
        )
        self.assertEqual(self.plan()["total"], 120)
        with self.assertRaises(ValueError):
            self.call("log-activity", **self.record)

    def test_overlap_and_invalid_minutes(self):
        self.call("log-activity", **self.record)
        for patch in [
            dict(unit="unknown"),
            dict(started="2027-01-11T09:50"),
            dict(excluded={"waiting": 45}),
            dict(excluded={"waiting": -1}),
            dict(excluded={"ai": 10}),
            dict(excluded={"rest": True}),
            dict(
                reference="2",
                started="2027-01-11T01:10+00:00",
                ended="2027-01-11T02:30+00:00",
            ),
        ]:
            with self.assertRaises(ValueError):
                self.call("log-activity", **dict(self.record, **patch))

    def test_busy_windows_and_cutoff(self):
        busy = [
            dict(start="18:05", end="18:30"),
            dict(start="18:20", end="18:45"),
            dict(start="19:35", end="19:40"),
        ]
        result = self.plan(start="2027-01-11T18:00", busy=busy, break_minutes=5)
        self.assertEqual(
            result["blocks"],
            [
                dict(start="18:00", end="18:05", direction="code"),
                dict(start="18:45", end="19:35", direction="code"),
                dict(start="19:40", end="19:45", direction="code"),
                dict(start="19:50", end="20:00", direction="oral"),
            ],
        )
        self.assertEqual(result["total"], 70)
        self.assertFalse(self.plan(rest=True, busy=busy)["blocks"])
        self.assertFalse(self.plan(start="2027-01-16T09:00")["blocks"])

    def test_no_time_remaining(self):
        self.call("log-activity", **dict(self.record, ended="2027-01-11T11:20"))
        self.assertFalse(self.plan(direct="A")["blocks"])

    def test_exam_completed_leaves_maintenance_cap(self):
        self.call(
            "register",
            definition=dict(
                course=dict(
                    name="B",
                    strategy="exam",
                    minutes=70,
                    goal="pass",
                    priority_until="2027-01-12",
                )
            ),
            evidence="urgent",
        )
        self.call(
            "log-activity", **dict(self.record, course="B", unit="B", complete=True)
        )
        estimate = self.plan()
        self.assertEqual(estimate["total"], 15)
        self.assertFalse(self.plan(direct="B")["blocks"])
        later = self.plan(start="2027-01-13T09:00")
        self.assertEqual(later["total"], 120)

    def test_pace_and_weight_with_evidence_only(self):
        self.call(
            "register",
            definition=dict(
                course=dict(name="B", strategy="exam", minutes=120, goal="pass")
            ),
            evidence="setup",
        )
        self.assertEqual([c["minutes"] for c in self.plan()["changes"]], [60, 60])
        for i, day in enumerate(["2027-01-07", "2027-01-08"]):
            self.call(
                "log-activity",
                **dict(
                    self.record,
                    reference=str(i),
                    started=day + "T09:00",
                    ended=day + "T10:30",
                    complete=True,
                ),
            )
        result = self.plan()
        self.assertGreater(result["changes"][0]["minutes"], 60)
        self.assertIn("1.25", result["changes"][0]["reason"])
        self.assertEqual(sum(x["minutes"] for x in result["changes"]), 120)
        self.assertEqual(
            self.plan(start="2027-03-01T09:00")["changes"][0]["minutes"], 60
        )

    def test_recovered_weekly_time_unchanged(self):
        ws = self.root / "ws"
        self.call("init", path=str(ws))
        self.call("log-activity", **self.record)
        weekly = self.call("weekly", workspace=str(ws), day="2027-01-15")
        self.assertIn("A 20 分钟", weekly["report"])
        point = self.root / "point"
        dest = self.root / "dest"
        self.call(
            "bundle",
            workspace=str(ws),
            target=str(point),
            today=date(2027, 1, 15).isoformat(),
        )
        self.call("recover", source=str(point), target=str(dest))
        restored = run(
            "activity-summary",
            dict(first="2027-01-11", last="2027-01-15"),
            dest / "state",
        )
        self.assertEqual(restored["minutes"], 20)

    def test_random_calendar_invariants(self):
        import random

        from coach.catalog import Definition
        from coach.schedule import schedule

        rng = random.Random(7)
        courses = [
            Definition.parse(self.definition),
            Definition.parse(
                dict(
                    course=dict(
                        name="B", strategy="exam", goal="test", minutes=70, value=2
                    )
                )
            ),
        ]

        def clock(minutes):
            return f"{minutes // 60:02}:{minutes % 60:02}"

        def number(value):
            h, m = map(int, value.split(":"))
            return h * 60 + m

        for _ in range(500):
            busy = []
            for _ in range(rng.randrange(6)):
                a = rng.randrange(420, 1210)
                busy.append(dict(start=clock(a), end=clock(a + rng.randrange(1, 160))))
            start = rng.randrange(420, 1210)
            budget = rng.randrange(0, 410)
            energy = rng.random()
            result = schedule(
                courses,
                start="2027-01-11T" + clock(start),
                minutes=budget,
                busy=busy,
                energy=energy,
                break_minutes=rng.randrange(18),
                return_unit="oral",
            )
            self.assertLessEqual(result["total"], min(190, int(budget * energy)))
            actual = 0
            for block in result["blocks"]:
                first, last = number(block["start"]), number(block["end"])
                self.assertTrue(start <= first < last <= 1200)
                self.assertTrue(
                    all(
                        number(r["end"]) <= first or number(r["start"]) >= last
                        for r in busy
                    )
                )
                actual += last - first
                start = last
            self.assertEqual(actual, result["total"])
