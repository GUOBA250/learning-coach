import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from coach import bootstrap, evidence, local
from coach.__main__ import run
from packages.bridge.bridge import load_checker
from tests.test_core import page, turn


class SubjectTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "state"
        self.ws = self.base / "workspace"
        bootstrap.initialize(self.ws)
        self.thread = str(uuid4())
        self.call(
            "register", request="创建英语教练，目标阅读，每天20分钟", evidence="test"
        )
        self.call(
            "bind",
            subject="英语",
            page=page(self.thread, turn("marker")),
            marker="marker",
        )
        self.first = dict(
            course="英语",
            topic="A",
            question="why",
            answer="a",
            reference="one",
            source="verified original",
            day="2027-01-05",
            due="2027-01-06",
            phase="practice",
            next_step="try again",
        )

    def call(self, op, **data):
        return run(op, data, self.home)

    def finish(self, mode="teach", course="英语", **extra):
        state = self.call(
            "begin",
            course=course,
            goal="test",
            minutes=10,
            mode=mode,
            items=[dict(id="A", question="why")],
            **extra,
        )
        task = state["task"]
        sid = task["segment_id"]
        assisted = mode != "independent"
        payload = {key: task[key] for key in ("protocol", "task_id", "segment_id")}
        payload.update(
            kind="finish",
            items=[
                dict(
                    id="A",
                    answer="written answer",
                    hints=["one"] if assisted else [],
                    outcome="assisted_pass" if assisted else "answered",
                    gap="",
                    next_step="review",
                )
            ],
        )
        pages = [
            page(
                state["thread"],
                turn("教学结束", json.dumps(payload)),
                turn("written answer"),
                turn(state["prompt"]),
            )
        ]
        self.call("sync", segment_id=sid, pages=pages, close=True)
        return task

    def test_complete_course_and_separate_retest(self):
        task = self.finish()
        sid = task["segment_id"]
        call = dict(segment_id=sid, today="2027-01-05", due="2027-01-06")
        self.assertEqual(self.call("import-lesson", **call), {"A": "2027-01-06"})
        self.call("import-lesson", **call)
        self.assertFalse(self.call("inbox"))
        self.assertEqual(len(self.call("course-records", course="英语")), 1)
        self.assertEqual(self.call("course-due", course="英语", day="2027-01-05"), [])
        next_task = self.call("study", start="2027-01-06T10:00", minutes=30)
        self.assertEqual(next_task["review"]["id"], "A")
        self.assertNotIn("written answer", str(next_task))
        self.call(
            "measure",
            course="英语",
            source=dict(segment_id=sid, item="A"),
            dimensions={"概念": dict(reason="verified answer", outcome="partial")},
        )
        test = self.finish(mode="independent")
        sid = test["segment_id"]
        reference = "LC-INDEPENDENT/" + test["task_id"] + "/A"
        request = dict(segment_id=sid, day="2027-01-06", references={"A": reference})
        with self.assertRaises(ValueError):
            self.call("verify-independent", **request)
        answer = dict(
            self.first,
            day="2027-01-06",
            phase="independent",
            answer="written answer",
            due=None,
            reference=reference,
            outcome="met",
            declaration="without hints",
            judgement="checked",
        )
        for change in (
            dict(answer="edited"),
            dict(question="another"),
            dict(topic="B"),
            dict(reference="LC-INDEPENDENT/fake/A"),
            dict(phase="practice"),
        ):
            with self.assertRaises(ValueError):
                self.call("course-record", **dict(answer, **change))
        with self.assertRaises(ValueError):
            local.actions(self.home)["course-record"](**answer)
        self.assertEqual(len(self.call("course-records", course="英语")), 1)
        self.call("course-record", **answer)
        self.call("verify-independent", **request)
        self.call("verify-independent", **request)
        self.assertFalse(self.call("inbox"))
        self.assertFalse(self.call("course-due", course="英语", day="2027-01-07"))
        self.call(
            "measure",
            course="英语",
            source=dict(course_reference=reference, item="A"),
            dimensions={
                "概念": dict(reason="verified independent answer", outcome="met")
            },
        )
        axes = self.call("dimensions", course="英语", day="2027-01-07")["dimensions"][
            "概念"
        ]
        self.assertEqual(axes["practice"]["result"], "部分达到")
        self.assertEqual(axes["independent"]["result"], "达到")
        self.assertEqual(
            len(
                self.call("weekly", workspace=self.ws, day="2027-01-08")["summary"][
                    "lessons"
                ]
            ),
            1,
        )
        self.assertFalse(list(evidence.events(self.ws)))
        weekly = self.call("weekly", workspace=self.ws, day="2027-01-08")["summary"]
        self.assertEqual(
            weekly["course_outcomes"]["英语"], {"独立通过": 1, "辅导练习": 1}
        )
        self.assertFalse(weekly["due"])
        earlier = self.call("weekly", workspace=self.ws, day="2027-01-05")["summary"]
        self.assertEqual(
            earlier["due"], [dict(ledger="英语", id="A", due="2027-01-06")]
        )

    def test_lite_no_grades_on_first_practice_or_after_hints(self):
        api = local.actions(self.home)
        api["course-record"](**self.first)
        api["course-record"](**self.first)
        for overrides in [
            dict(day="2027-01-05"),
            dict(hints=["hint"]),
            dict(declaration=""),
            dict(judgement=""),
            dict(topic="B"),
        ]:
            data = dict(
                self.first,
                reference="second",
                phase="independent",
                day="2027-01-06",
                due=None,
                outcome="met",
                declaration="verified",
                judgement="checked",
            )
            with self.assertRaises(ValueError):
                api["course-record"](**{**data, **overrides})
        self.assertEqual(len(api["course-records"](course="英语")), 1)
        with self.assertRaises(ValueError):
            api["course-record"](**dict(self.first, answer="edited"))
        with self.assertRaises(ValueError):
            api["course-record"](**dict(self.first, reference="LC2/fake"))
        self.assertEqual(
            api["course-due"](course="英语", day="2027-01-06")[0]["id"], "A"
        )

    def test_fullstack_independent_verification(self):
        name = load_checker().FILES[0]
        evidence.introduce(self.ws, "2027-01-04", name, "A", "title", "book")
        event = dict(
            course="web",
            reference="first",
            ledger=name,
            id="A",
            phase="first_practice",
            source="learner",
            day="2027-01-04",
            question="why",
            answer="first",
            judgement="initial",
            score=2,
        )
        self.call(
            "register",
            definition=dict(
                course=dict(name="web", strategy="fullstack", minutes=10, goal="learn")
            ),
            evidence="test",
        )
        self.call(
            "bind", subject="web", page=page(str(uuid4()), turn("web")), marker="web"
        )
        self.call(
            "answer-record",
            workspace=self.ws,
            event=event,
            expected=evidence.preview(self.ws, event)["row_hash"],
        )
        task = self.finish(
            mode="independent", course="web", workspace=self.ws, ledger=name
        )
        ref = "LC-INDEPENDENT/" + task["task_id"] + "/A"
        sid = task["segment_id"]
        with self.assertRaises(ValueError):
            self.call(
                "verify-independent",
                day="2027-01-05",
                references={"A": "first"},
                segment_id=sid,
            )
        actual = dict(
            event,
            day="2027-01-05",
            answer="written answer",
            phase="independent",
            reference=ref,
        )
        before = (self.ws / name).read_bytes()
        row_hash = evidence.preview(self.ws, actual)["row_hash"]
        with self.assertRaises(ValueError):
            self.call(
                "answer-record",
                workspace=self.ws,
                event=dict(actual, answer="wrong"),
                expected=row_hash,
            )
        with self.assertRaises(ValueError):
            local.actions(self.home)["answer-record"](
                workspace=self.ws, event=actual, expected=row_hash
            )
        self.assertEqual((self.ws / name).read_bytes(), before)
        self.call(
            "answer-record",
            workspace=self.ws,
            event=actual,
            expected=evidence.preview(self.ws, actual)["row_hash"],
        )
        self.assertEqual(
            self.call(
                "verify-independent",
                day="2027-01-05",
                references={"A": ref},
                segment_id=sid,
            ),
            {"A": ref},
        )
        self.assertFalse(self.call("inbox"))
        with self.assertRaises(ValueError):
            self.call(
                "import-lesson", segment_id=sid, today="2027-01-05", due="2027-01-06"
            )
        with self.assertRaises(ValueError):
            self.call("course-record", **dict(self.first, course="web"))

    def test_tampered_receipt(self):
        sid = self.finish()["segment_id"]
        path = self.home / "lessons" / (sid + ".json")
        state = json.loads(path.read_bytes())
        state["receipt"]["items"][0]["answer"] = "not spoken"
        path.write_text(json.dumps(state))
        with self.assertRaises(ValueError):
            self.call(
                "import-lesson", segment_id=sid, today="2027-01-05", due="2027-01-06"
            )
        self.assertFalse(self.call("course-records", course="英语"))

    def test_restore_and_preserve_deadlines(self):
        with self.assertRaises(ValueError):
            self.call("course-record", **dict(self.first, due=None))
        self.call("course-record", **self.first)
        backup = self.base / "backup"
        self.call("bundle", workspace=self.ws, target=backup, today="2027-01-05")
        self.assertEqual(
            json.loads((backup / "bundle.json").read_bytes())["version"], 3
        )
        copy = self.base / "restored"
        self.call("recover", source=backup, target=copy)
        data = dict(course="英语", day="2027-01-06")
        self.assertEqual(
            run("course-due", data, copy / "state"), self.call("course-due", **data)
        )
