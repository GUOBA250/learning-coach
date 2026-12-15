import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from coach.__main__ import run
from coach.continuity import cached
from coach.store import Journal
from tests.test_core import page, turn


class Continuity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.key = str(uuid4())
        self.call(
            "bind", subject="Demo", page=page(self.key, turn("marker")), marker="marker"
        )
        self.request = dict(
            subject="Demo",
            strategy="exam",
            goal="study",
            minutes=20,
            items=[dict(id="A", question="what")],
        )
        self.state = self.call(
            "start", **self.request, profile=["sensitive local example"]
        )
        self.segment = self.state["task"]["segment_id"]

    def call(self, op, **kwargs):
        return run(op, kwargs, self.home)

    def end(self, state, checkpoint=False, skip=False):
        data = {k: state["task"][k] for k in ("protocol", "task_id", "segment_id")}
        data.update(
            kind="checkpoint" if checkpoint else "finish",
            items=[
                dict(
                    id="A",
                    outcome="not_started" if skip else "assisted_pass",
                    answer="" if skip else "my reply",
                    gap="",
                    hints=[],
                    next_step="later",
                )
            ],
        )
        return page(
            state["thread"],
            turn("保存断点" if checkpoint else "教学结束", json.dumps(data)),
            turn("my reply"),
            turn(state["prompt"]),
        )

    def test_single_claim(self):
        self.call("claim", segment_id=self.segment)
        with self.assertRaises(ValueError):
            self.call("claim", segment_id=self.segment)
        with self.assertRaises(ValueError):
            self.call("start", **self.request)
        self.call("cancel", segment_id=self.segment, reason="declined")
        self.assertFalse(self.call("inbox"))
        with self.assertRaises(ValueError):
            self.call(
                "sync",
                segment_id=self.segment,
                pages=[self.end(self.state)],
                close=True,
            )

    def test_interrupt(self):
        intermediate = turn("intermediate")
        self.call(
            "sync",
            segment_id=self.segment,
            pages=[page(self.key, intermediate, turn(self.state["prompt"]))],
        )
        result = self.call("detach")
        self.assertEqual(result["changed"][0]["status"], "interrupted")
        self.assertEqual(
            self.call("status", segment_id=self.segment)["last_confirmed"],
            intermediate["id"],
        )
        self.assertFalse(self.call("detach")["changed"])
        with self.assertRaises(ValueError):
            self.call(
                "bind", subject="Demo", page=page(self.key, turn("old")), marker="old"
            )
        new = str(uuid4())
        self.call("bind", subject="Demo", page=page(new, turn("new")), marker="new")
        successor = self.call(
            "resume",
            segment_id=self.segment,
            minutes=15,
            summary="verified stopping point",
        )
        self.assertEqual(successor["thread"], new)
        self.assertNotIn("sensitive local example", successor["prompt"])
        self.assertNotIn(self.key, successor["prompt"])
        self.assertTrue(successor["task"]["continuity"]["unconfirmed"])
        with self.assertRaises(ValueError):
            self.call("resume", segment_id=self.segment, minutes=10)

    def test_ended_before_crash(self):
        self.call("sync", segment_id=self.segment, pages=[self.end(self.state)])
        self.call("detach")
        self.assertEqual(
            self.call("status", segment_id=self.segment)["status"], "finish"
        )
        with self.assertRaises(ValueError):
            self.call("cancel", segment_id=self.segment, reason="remove")

    def test_partial_carry(self):
        self.call(
            "sync",
            segment_id=self.segment,
            pages=[self.end(self.state, True)],
            close=True,
        )
        later = self.call("resume", segment_id=self.segment, minutes=10)
        self.assertNotIn("my reply", later["prompt"])
        result = self.call(
            "sync",
            segment_id=later["task"]["segment_id"],
            pages=[self.end(later, skip=True)],
            close=True,
        )
        self.assertEqual(result["receipt"]["sources"]["A"], self.segment)
        self.assertEqual(result["receipt"]["items"][0]["answer"], "my reply")

    def test_cursor_mismatch(self):
        first = page(self.key, turn("x"))
        first["page"]["nextCursor"] = "1"
        other = page(self.key, turn(self.state["prompt"]))
        other["cursor"] = "2"
        with self.assertRaises(ValueError):
            self.call("sync", segment_id=self.segment, pages=[first, other])
        journal = Journal(self.home / "journal.sqlite")
        self.addCleanup(journal.db.close)
        self.assertEqual(cached(journal, self.state), [])

    def test_hidden_truncation(self):
        data = self.end(self.state)
        data["turns"][1]["items"][0]["content"][0]["truncated"] = True
        with self.assertRaises(ValueError):
            self.call("sync", segment_id=self.segment, pages=[data], close=True)

    def test_later_lesson(self):
        with self.assertRaises(ValueError):
            self.call(
                "sync",
                segment_id=self.segment,
                pages=[
                    page(
                        self.key,
                        turn("LC2 another opening"),
                        turn(self.state["prompt"]),
                    )
                ],
            )

    def test_incomplete_end(self):
        doc = page(self.key, turn("教学结束", "unfinished"), turn(self.state["prompt"]))
        with self.assertRaises(ValueError):
            self.call("sync", segment_id=self.segment, pages=[doc], close=True)
        self.call("detach")
        self.assertTrue(self.call("status", segment_id=self.segment)["review_required"])

    def test_existing_legacy_route(self):
        from packages.bridge.bridge import Bridge

        target = str(uuid4())
        root = self.home / "legacy"
        root.mkdir()
        legacy = Bridge(root)
        legacy.bind(target)
        self.call(
            "migrate-routes",
            workspace=root,
            subject="legacy",
            page=page(target, turn("x")),
        )
        self.assertEqual(self.call("route", subject="legacy"), target)
        with self.assertRaises(ValueError):
            self.call(
                "migrate-routes",
                workspace=root,
                subject="other",
                page=page(self.key, turn("x")),
            )

    def test_legacy_retired(self):
        from packages.bridge.bridge import Bridge

        target = str(uuid4())
        root = self.home / "legacy"
        root.mkdir()
        legacy = Bridge(root)
        legacy.bind(target)
        legacy.switch_account()
        for _ in range(2):
            result = self.call("migrate-routes", workspace=root, subject="legacy")
            self.assertEqual(result["imported_retired"], 1)
        with self.assertRaises(ValueError):
            self.call(
                "bind", subject="unused", page=page(target, turn("t")), marker="t"
            )

    def test_pagination(self):
        from coach.native import read_pages

        request = self.call("read-request", segment_id=self.segment)
        first = page(self.key, turn("a"))
        first["page"]["nextCursor"] = "go"
        second = page(self.key, turn(self.state["prompt"]))
        pages = list(
            read_pages(
                lambda **kw: second if kw.get("cursor") == "go" else first, request
            )
        )
        self.assertEqual(len(pages), 2)
        result = self.call("sync", segment_id=self.segment, pages=pages)
        self.assertEqual(result["added"], 2)
        request = self.call("read-request", segment_id=self.segment)
        self.assertEqual(len(list(read_pages(lambda **kw: first, request))), 1)
        self.assertEqual(
            self.call("evidence", segment_id=self.segment)["turns"][0]["answer"], "a"
        )

    def test_repeated_cursor(self):
        from coach.native import read_pages

        request = self.call("read-request", segment_id=self.segment)
        first = page(self.key, turn("a"))
        first["page"]["nextCursor"] = "go"
        with self.assertRaises(ValueError):
            list(read_pages(lambda **kw: first, request))

    def test_cannot_displace_lesson(self):
        with self.assertRaises(ValueError):
            self.call(
                "bind",
                subject="Demo",
                page=page(str(uuid4()), turn("replace")),
                marker="replace",
            )
