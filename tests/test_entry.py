from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from coach import local, practice
from coach.__main__ import run
from packages.bridge.bridge import load_checker
from tests.test_core import page, turn


class Entry(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "state"
        self.ws = self.home.parent / "source"
        run("init", dict(path=self.ws), self.home)
        checker = load_checker()
        for track, ident in [(0, "A"), (0, "BB-ENG-ONCE"), (1, "P"), (2, "LC-24")]:
            file = self.ws / checker.FILES[track]
            flag = "是" if track == 2 else "不适用"
            row = f"| {ident} | exercise {ident} | 已练 | prior | - | 待核 | 2027-01-01 | {flag} | {ident} | hidden hint | secret answer |"
            file.write_text(
                file.read_text().replace(checker.END, row + "\n" + checker.END)
            )
        for channel in ("oral", "project", "algorithm", "engineering"):
            self.add(channel, "fullstack", {"activity": channel})
        self.add("math", "exam", {})
        self.add("physics", "self-study", {})

    def add(self, name, strategy, channels):
        return run(
            "register",
            dict(
                evidence="spec",
                definition=dict(
                    course=dict(
                        name=name, goal="review", strategy=strategy, minutes=50
                    ),
                    units=[dict(label="activity", minutes=50)],
                    channels=channels,
                ),
            ),
            self.home,
        )

    def select(self, direct=None, **data):
        return run(
            "study",
            dict(
                workspace=self.ws,
                direct=direct,
                **{"start": "2027-01-05T09:00", "minutes": 40, **data},
            ),
            self.home,
        )

    def test_one_question_no_solution(self):
        for channel, item, site in (
            ("oral", "A", "chat"),
            ("project", "P", "WebStorm"),
            ("algorithm", "LC-24", "LeetCode"),
            ("engineering", "BB-ENG-ONCE", "practice-room"),
        ):
            result = self.select(channel)
            self.assertEqual((result["item"], result["surface"]), (item, site))
            self.assertNotIn("secret answer", str(result))
            self.assertNotIn("hidden hint", str(result))
            self.assertEqual(
                set(result["plan"]["blocks"][0]), {"direction", "start", "end"}
            )
            lite = local.actions(self.home)["study"](
                start="2027-01-05T09:00", minutes=40, direct=channel, workspace=self.ws
            )
            self.assertEqual(lite["item"], item)
        self.assertFalse((self.home / "practice-room").exists())
        self.assertEqual(self.select("physics")["action"], "confirm_self_study")
        self.assertEqual(self.select("math")["surface"], "paper")
        with self.assertRaises(ValueError):
            self.add("bad", "exam", {"activity": "algorithm"})

    def test_same_label_direct_and_unified(self):
        automatic = self.select()
        single = self.select(automatic["course"])
        self.assertEqual(single["channel"], automatic["channel"])
        self.assertEqual(single.get("item"), automatic.get("item"))

    def test_prepare_only_with_due_work(self):
        self.assertEqual(
            self.select("engineering", rest=True, prepare_room=True)["action"], "stop"
        )
        self.assertEqual(
            self.select("engineering", start="2026-12-24T10:00", prepare_room=True)[
                "action"
            ],
            "check_sources",
        )
        self.assertFalse((self.home / "practice-room").exists())
        with self.assertRaises(ValueError):
            self.select("engineering", priority="A", prepare_room=True)
        a = self.select("engineering", prepare_room=True)
        self.assertEqual(a["exercise"], "Once")
        self.assertEqual(a["draft"]["mode"], "independent")
        self.assertEqual(a["draft"]["revision"], practice.digest(b""))
        b = self.select("engineering", prepare_room=True)
        self.assertEqual(a["draft"]["attempt"], b["draft"]["attempt"])

    def test_reconcile_lesson_before_starting(self):
        name = "engineering"
        run(
            "bind",
            dict(subject=name, page=page(str(uuid4()), turn("room")), marker="room"),
            self.home,
        )
        run(
            "begin",
            dict(
                course=name,
                goal="study",
                minutes=15,
                items=[dict(id="A", question="why")],
            ),
            self.home,
        )
        result = self.select(name, prepare_room=True)
        self.assertEqual(result["action"], "check_lesson")
        self.assertNotIn("title", result)
        self.assertFalse((self.home / "practice-room").exists())
        self.assertEqual(self.select("algorithm")["action"], "independent")

    def test_partial_units_and_short_maintenance(self):
        from coach.catalog import Definition
        from coach.schedule import schedule

        stacked = Definition.parse(
            dict(
                course=dict(
                    name="course", strategy="fullstack", minutes=50, goal="review"
                ),
                units=[dict(label="first", minutes=30), dict(label="last", minutes=20)],
                channels=dict(course="oral", first="project", last="engineering"),
                review_limit=10,
            )
        )
        urgent = Definition.parse(
            dict(
                course=dict(
                    name="urgent",
                    strategy="exam",
                    minutes=15,
                    goal="test",
                    priority_until="2027-01-09",
                )
            )
        )
        opts = dict(start="2027-01-05T10:00", minutes=30)
        short = schedule([stacked, urgent], **opts)
        self.assertEqual(short["blocks"][-1]["direction"], "course")
        self.assertEqual(short["total"], 25)
        done = dict(
            course="course",
            unit="first",
            started="2027-01-05T09:25",
            ended="2027-01-05T09:55",
            minutes=30,
            complete=True,
            planned=30,
        )
        remaining = schedule([stacked], records=[done], **opts)
        self.assertEqual(remaining["blocks"][0]["direction"], "last")
        self.assertEqual(remaining["total"], 20)
