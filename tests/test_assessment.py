from unittest import TestCase

from coach import evidence
from coach.__main__ import run
from tests import test_evidence, test_practice, test_workflow


def enroll(home, name="engineering"):
    return run(
        "register",
        dict(
            definition=dict(
                course=dict(name=name, strategy="fullstack", goal="code", minutes=60)
            ),
            evidence="course request",
        ),
        home,
    )


def outcome(value="met"):
    return dict(outcome=value, reason="observed in the submitted answer")


class Measures(TestCase):
    def setUp(self):
        test_practice.Practice.setUp(self)
        test_evidence.Evidence.setUp(self)
        self.workspace = self.root
        self.root = self.home / "practice-room"
        enroll(self.home)
        evidence.introduce(
            self.workspace,
            "2026-12-10",
            self.ledger,
            "ENG",
            "coding",
            "question list",
            "ROOM/PromiseAll",
        )
        path = self.workspace / self.ledger
        path.write_text(path.read_text().replace("coding | 未讲", "coding | 已练"))
        self.review = dict(
            course="engineering",
            workspace=self.workspace,
            ledger=self.ledger,
            item="ENG",
            day="2026-12-11",
            phase="independent",
            judgement="checked",
            score=2,
            declaration="independent",
            test_evidence="verified tests",
            full_code=True,
        )

    start = test_practice.Practice.start
    queue = test_practice.Practice.queue
    edit = test_practice.Practice.edit

    def send(self, helped=False):
        if helped:
            self.queue(self.session, "求助")
        req = self.queue(self.edit("sample source"), "提交")
        self.review["ident"] = req["id"]
        run("ack", dict(id=req["id"], evidence="received"), self.home)
        self.ref = dict(
            course="engineering",
            workspace=self.workspace,
            source={"reference": "LCROOM/" + req["id"]},
        )
        return req

    def save(self, **overrides):
        doc = run("practice-review", {**self.review, **overrides}, self.home)
        commit = dict(
            workspace=self.workspace, event=doc["event"], expected=doc["row_hash"]
        )
        with self.assertRaises(ValueError):
            run(
                "answer-record",
                {**commit, "event": {**doc["event"], "answer": "other answer"}},
                self.home,
            )
        result = run("answer-record", commit, self.home)
        self.assertEqual(run("answer-record", commit, self.home), result)
        return result

    def report(self, **overrides):
        return run(
            "dimensions",
            dict(
                course="engineering",
                workspace=self.workspace,
                day="2026-12-11",
                **overrides,
            ),
            self.home,
        )

    def measure(self, **dims):
        return run("measure", dict(**self.ref, dimensions=dims), self.home)

    def test_actual_submission(self):
        req = self.send()
        for bad in (
            dict(test_evidence=""),
            dict(full_code=False),
            dict(declaration=""),
            dict(item="A"),
            dict(score=3),
        ):
            with self.assertRaises(ValueError):
                run("practice-review", {**self.review, **bad}, self.home)
        saved = self.save()
        self.assertEqual(saved["event"]["answer"], req["code"])
        self.assertEqual(
            self.measure(实现=outcome(), 保持=outcome()),
            self.measure(实现=outcome(), 保持=outcome()),
        )
        with self.assertRaises(ValueError):
            self.measure(实现=outcome("gap"))
        d = self.report()["dimensions"]
        self.assertEqual(d["实现"]["independent"]["result"], "达到")
        self.assertEqual(d["实现"]["practice"], "待测")
        self.assertEqual(d["表达"]["independent"], "待测")
        self.assertEqual(self.report(topic="A")["observations"], 0)
        ledger = self.workspace / self.ledger
        ledger.write_text(ledger.read_text().replace(saved["marker"], "missing"))
        with self.assertRaises(ValueError):
            self.report()

    def test_help_remains_practice(self):
        self.send(True)
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.save(phase="assisted")["after"]["原评分"], "-")
        with self.assertRaises(ValueError):
            self.measure(保持=outcome())
        self.measure(实现=outcome())
        d = self.report()["dimensions"]["实现"]
        self.assertEqual(d["practice"]["result"], "达到")
        self.assertEqual(d["independent"], "待测")

    def test_failed_and_edited(self):
        req = self.send()
        self.save(score=1, gap="missing case")
        for key in ("实现", "计算"):
            with self.assertRaises(ValueError):
                self.measure(**{key: outcome()})
        self.measure(实现=outcome("partial"))
        (self.root / req["source"]).write_text("new")
        with self.assertRaises(ValueError):
            run("practice-review", self.review, self.home)

    def test_ambiguous_legacy_answer(self):
        doc = evidence.preview(self.workspace, self.event)
        evidence.commit(self.workspace, self.event, doc["row_hash"])
        self.ref = dict(
            course="engineering",
            workspace=self.workspace,
            source={"reference": self.event["reference"]},
        )
        enroll(self.home, "second")
        with self.assertRaises(ValueError):
            self.measure(表达=outcome())


class LessonMeasures(TestCase):
    def test_import_first(self):
        test_workflow.Workflow.setUp(self)
        enroll(self.root)
        options = dict(
            course="engineering",
            source={"segment_id": self.segment, "item": "BB-A"},
            dimensions={"理解": outcome()},
        )
        test_workflow.Workflow.close(self)
        with self.assertRaises(ValueError):
            run("measure", options, self.root)
        self.room.import_lesson(self.segment, "2026-12-14", "2026-12-15")
        run("measure", options, self.root)
        d = run("dimensions", dict(course="engineering", day="2026-12-14"), self.root)[
            "dimensions"
        ]["理解"]
        self.assertEqual(d["independent"], "待测")
        self.assertEqual(d["practice"]["result"], "达到")
        self.assertEqual(d["practice"]["source"], options["source"])


class HistoricalMeasures(TestCase):
    def test_later_cold_score_is_not_a_future_error(self):
        test_evidence.Evidence.setUp(self)
        home = self.root.parent / "home"
        enroll(home)
        for day, score in (("2026-12-11", 1), ("2026-12-14", 2)):
            event = dict(
                self.event, course="engineering", day=day, reference=day, score=score
            )
            preview = evidence.preview(self.root, event)
            evidence.commit(self.root, event, preview["row_hash"])
            run(
                "measure",
                dict(
                    course="engineering",
                    workspace=self.root,
                    source=dict(reference=day),
                    dimensions={"表达": outcome("met" if score == 2 else "partial")},
                ),
                home,
            )
        for day, count in (("2026-12-11", 1), ("2026-12-14", 2)):
            report = run(
                "dimensions",
                dict(course="engineering", day=day, workspace=self.root),
                home,
            )
            self.assertEqual(report["observations"], count)
            self.assertEqual(report["dimensions"]["表达"]["independent"]["day"], day)
