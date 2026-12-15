import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from coach import practice
from coach.__main__ import run


class Practice(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        self.root = self.home / "practice-room"
        self.session = self.start()
        self.folder = self.root / self.session["exercise"] / self.session["attempt"]

    def start(self, ref="lesson", exercise="PromiseAll"):
        return run(
            "prepare-practice",
            dict(exercise=exercise, mode="independent", reference=ref),
            self.home,
        )

    def edit(self, text):
        (self.folder / "draft.js").write_text(text)
        return run("practice-view", {}, self.home)

    def queue(self, view, text):
        return run(
            "practice-action",
            dict(
                text=text, **{k: view[k] for k in ("attempt", "exercise", "revision")}
            ),
            self.home,
        )

    def test_fresh_and_resume(self):
        self.assertEqual((self.folder / "draft.js").read_bytes(), b"")
        view = self.edit("x")
        self.assertEqual(self.start()["revision"], view["revision"])
        self.assertNotIn("code", view)
        with self.assertRaises(ValueError):
            self.start(exercise="Debounce")
        other = self.start("other", "Debounce")
        self.assertNotEqual(other["attempt"], view["attempt"])
        with self.assertRaises(ValueError):
            self.queue(view, "我写好了")
        self.assertEqual((self.folder / "draft.js").read_text(), "x")
        self.assertEqual(self.start()["attempt"], view["attempt"])

    def test_action_is_bound_to_saved_version(self):
        a = self.edit("first")
        b = self.edit("edited")
        with self.assertRaises(ValueError):
            self.queue(a, "提交")
        for phrase in ("不要提交", "还没写好", "不要求助", "测试好了"):
            with self.assertRaises(ValueError):
                self.queue(b, phrase)
        first = self.queue(b, "我写好了")
        second = self.queue(b, "提交")
        self.assertEqual(first, second)
        self.assertEqual(run("pending", {}, self.home), [first])
        self.assertFalse(first["changed_since_first"])
        self.assertEqual((self.folder / "first.js").read_text(), "edited")

    def test_help_and_assessment_are_distinct(self):
        with self.assertRaises(ValueError):
            self.queue(self.session, "提交")
        blank = self.queue(self.session, "求助")
        self.assertEqual(blank["code"], "")
        view = self.edit("after")
        follow = self.queue(view, "好了")
        self.assertTrue(follow["helped_before"])
        self.assertTrue(follow["changed_since_first"])
        self.assertEqual(len(run("pending", {}, self.home)), 2)
        record = dict(id=follow["id"], evidence="read back")
        with self.assertRaises(ValueError):
            run("ack", dict(**record, status="assessed"), self.home)
        run("ack", record, self.home)
        run("ack", record, self.home)
        self.assertEqual(self.queue(view, "提交")["status"], "delivered")
        run("ack", dict(**record, status="assessed"), self.home)
        self.assertEqual(self.queue(view, "提交")["status"], "assessed")
        self.assertEqual(run("pending", {}, self.home), [blank])

    def test_request_keeps_test_snapshot(self):
        view = self.edit("first")
        report = dict(revision=view["revision"], passed=1)
        check = self.folder / ("check-" + view["revision"] + ".json")
        check.write_text(json.dumps(report))
        item = self.queue(view, "提交")
        self.assertEqual(item["report"], report)
        check.write_text(json.dumps(dict(revision="bad")))
        self.assertEqual(run("pending", {}, self.home)[0]["report"], report)
        (self.root / item["source"]).write_text("tampered")
        with self.assertRaises(ValueError):
            run("pending", {}, self.home)

    def test_old_queue_identifier_preserved(self):
        other = self.root / "PromiseAll/legacy"
        other.mkdir()
        (other / "help-old.js").write_text("a")
        new = run("pending", {}, self.home)
        old = practice.pending(self.root / "PromiseAll", self.home)
        self.assertEqual(old[0]["id"], new[0]["id"])
        practice.acknowledge(self.root / "PromiseAll", self.home, old[0]["id"], "read")
        self.assertFalse(run("pending", {}, self.home))

    def test_no_arbitrary_tasks_or_links(self):
        with self.assertRaises(ValueError):
            self.start("other", "../bad")
        elsewhere = self.home / "outside"
        elsewhere.write_text("unrelated")
        draft = self.folder / "draft.js"
        draft.unlink()
        draft.symlink_to(elsewhere)
        with self.assertRaises(ValueError):
            run("practice-view", {}, self.home)
        self.assertEqual(elsewhere.read_text(), "unrelated")
