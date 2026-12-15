import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from coach import archive, domains, planner, session
from coach.store import Journal
from packages.bridge.bridge import load_checker

DAY = date(2026, 12, 14)


def turn(text, reply="ok"):
    return {
        "id": str(uuid4()),
        "status": "completed",
        "items": [
            {"type": "userMessage", "content": [{"type": "text", "text": text}]},
            {"type": "agentMessage", "text": reply},
        ],
    }


def page(thread, *turns):
    return {
        "thread": {"kind": "chatgpt", "id": thread},
        "page": {"order": "newest_first"},
        "turns": list(turns),
    }


class Lab(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.j = Journal(self.root / "journal.sqlite")
        self.addCleanup(self.j.db.close)
        self.id = str(uuid4())
        self.bind = page(self.id, turn("marker"))
        self.j.bind("English", self.bind, "marker")
        self.items = [{"id": "A", "question": "q1"}, {"id": "B", "question": "q2"}]
        self.task = session.prepare("English", "exam", "read", 20, self.items)
        self.open = session.prompt(self.task)
        self.data = {k: self.task[k] for k in ("protocol", "task_id", "segment_id")}
        self.data.update(
            kind="finish",
            items=[
                {
                    "id": "A",
                    "answer": "example",
                    "outcome": "assisted_pass",
                    "gap": "",
                    "hints": ["hint"],
                    "next_step": "test",
                },
                {
                    "id": "B",
                    "answer": "",
                    "outcome": "not_started",
                    "gap": "",
                    "hints": [],
                    "next_step": "review",
                },
            ],
        )

    def pages(self):
        return [
            page(self.id, turn("教学结束", json.dumps(self.data)), turn("example")),
            page(self.id, turn(self.open), turn("outside lesson")),
        ]

    def test_sync(self):
        pages = self.pages()
        n, doc = self.j.sync("English", pages, self.open)
        self.assertEqual(n, 3)
        self.assertEqual(self.j.sync("English", pages, self.open)[0], 0)
        result = session.receipt(self.task, doc)
        self.assertEqual(result["assessment"], "pending_verification")
        self.assertEqual(result["items"][1]["outcome"], "not_started")
        pages[0]["turns"][0]["items"][1]["text"] = "edited"
        with self.assertRaises(ValueError):
            self.j.sync("English", pages, self.open)

    def test_native_escaped_receipt_keeps_raw_quote_matching(self):
        pages = self.pages()
        self.data["items"][0]["answer"] = "two_words"
        pages[0]["turns"][1] = turn("two_words")
        rendered = (
            json.dumps(self.data)
            .replace("_", r"\_")
            .replace("[", r"\[")
            .replace("]", r"\]")
        )
        self.assertEqual(
            session.wire_object(session.wire_text(r'{"regex":"\\[x\\]"}')),
            {"regex": r"\[x\]"},
        )
        pages[0]["turns"][0] = turn("教学结束", rendered)
        _, doc = self.j.sync("English", pages, self.open)
        result = session.receipt(self.task, doc)
        self.assertEqual(result["items"], self.data["items"])
        self.assertEqual(doc["turns"][0]["items"][1]["text"], rendered)
        doc["turns"][1] = turn(r"two\_words")
        with self.assertRaises(ValueError):
            session.receipt(self.task, doc)

    def test_incremental(self):
        pages = self.pages()
        self.j.sync("English", pages, self.open)
        head = pages[0]["turns"][0]
        n, doc = self.j.sync("English", [page(self.id, turn("new"), head)], self.open)
        self.assertEqual(n, 1)
        self.assertEqual(len(doc["turns"]), 4)

    def test_overlap(self):
        pages = self.pages()
        pages[1]["turns"].insert(0, pages[0]["turns"][-1])
        _, doc = self.j.sync("English", pages, self.open)
        self.assertEqual(len(doc["turns"]), 3)
        self.data["items"][1].update(answer="example", outcome="answered")
        doc["turns"][0] = turn("教学结束", json.dumps(self.data))
        with self.assertRaises(ValueError):
            session.receipt(self.task, doc)

    def test_wrong_thread(self):
        pages = self.pages()
        pages[1]["thread"]["id"] = str(uuid4())
        with self.assertRaises(ValueError):
            self.j.sync("English", pages, self.open)
        self.assertEqual(
            self.j.db.execute("select count(*) from turns").fetchone()[0], 0
        )

    def test_missing_page(self):
        with self.assertRaises(ValueError):
            self.j.sync("English", self.pages()[:1], self.open)
        self.assertEqual(
            self.j.db.execute("select count(*) from turns").fetchone()[0], 0
        )

    def test_forged(self):
        self.data["items"][0]["answer"] = "not user input"
        _, doc = self.j.sync("English", self.pages(), self.open)
        with self.assertRaises(ValueError):
            session.receipt(self.task, doc)

    def test_changed_segment(self):
        self.data["segment_id"] = str(uuid4())
        _, doc = self.j.sync("English", self.pages(), self.open)
        with self.assertRaises(ValueError):
            session.receipt(self.task, doc)

    def test_private(self):
        with self.assertRaises(ValueError):
            session.prepare(
                "English", "exam", "go", 10, self.items, "independent", profile=["hint"]
            )

    def test_switch(self):
        self.j.detach()
        with self.assertRaises(ValueError):
            self.j.route("English")
        with self.assertRaises(ValueError):
            self.j.bind("Other", self.bind, "marker")
        other = str(uuid4())
        self.j.bind("English", page(other, turn("new")), "new")
        self.assertEqual(self.j.route("English"), other)
        with self.assertRaises(ValueError):
            self.j.sync("English", self.pages(), self.open)

    def test_rules(self):
        self.j.remember("global", "*", "rule", "initial", "user", DAY, 1, locked=True)
        with self.assertRaises(ValueError):
            self.j.remember("global", "*", "rule", "override", "auto", DAY, 1)
        self.j.remember(
            "topic", "English", "note", "observation", "session", DAY, 0.6, expires=DAY
        )
        self.assertEqual(len(self.j.recall("English", DAY)), 2)
        self.assertEqual(len(self.j.recall("English", DAY + timedelta(days=1))), 1)
        self.assertEqual(len(self.j.recall("Other", DAY)), 1)

    def test_friday(self):
        fri = DAY + timedelta(days=4)
        self.assertFalse(self.j.friday(fri, False, "progress"))
        self.assertTrue(self.j.friday(fri, True, "progress"))
        self.assertFalse(self.j.friday(fri, True, "progress"))

    def test_plan(self):
        exam = planner.create("创建英语教练，目标阅读，每天25分钟，截止2027-03-01")
        urgent = planner.Course("exam", "exam", "goal", 30, priority_until=DAY)
        self.assertEqual(planner.plan([exam, urgent], DAY, 40, 0.5)[0]["minutes"], 20)
        self.assertEqual(
            planner.plan([exam, urgent], DAY, 40, 0.5)[0]["course"], "exam"
        )
        self.assertEqual(
            planner.plan([exam, urgent], DAY + timedelta(days=1), 40)[0]["course"],
            "英语",
        )
        self.assertFalse(planner.plan([exam], DAY, 40, rest=True))
        self.assertEqual(
            planner.plan([exam, urgent], DAY, 40, direct="英语")[0]["course"], "英语"
        )

    def test_review(self):
        due = domains.algorithm_review(
            DAY + timedelta(days=4),
            correct=True,
            independent=True,
            full_code=True,
            tested=True,
            saw_solution=True,
            corrected=False,
            complexity="",
        )
        self.assertEqual(due["next"], "2026-12-21")
        self.assertEqual(domains.gaps([{"score": 2}]), [])
        self.assertEqual(domains.assess("exam", [])["迁移"], "待测")

    def test_registered_indexes_survive_retirement_without_collecting_neighbors(self):
        from coach.bootstrap import initialize

        ws = self.root / "site"
        initialize(ws)
        folder = ws / archive.BRIDGE
        folder.mkdir()
        name = "courses/reading/index.md"
        other = "courses/other/index.md"
        for item in (name, other):
            (ws / item).parent.mkdir(parents=True)
            (ws / item).write_bytes(b"one")
        active = folder / "active-courses.json"
        past = folder / "archived-courses.json"
        active.write_text(json.dumps({"reading": name}))
        self.assertEqual(archive.course_indexes(ws), {name})
        past.write_bytes(active.read_bytes())
        self.assertEqual(archive.course_indexes(ws), {name})
        active.write_text("{}")
        backup = self.root / "snapshot"
        output = self.root / "copy"
        archive.snapshot(ws, backup, DAY)
        archive.restore(backup, output)
        self.assertEqual((output / name).read_bytes(), b"one")
        self.assertFalse((output / other).exists())

    def test_invalid_or_linked_course_map_stops_local_snapshot(self):
        ws = self.root / "bad"
        folder = ws / archive.BRIDGE
        folder.mkdir(parents=True)
        file = folder / "a-courses.json"
        index = ws / "course/index.md"
        index.parent.mkdir()
        index.write_text("notes")
        (ws / "link").symlink_to(index.parent)
        for path in (
            "../index.md",
            "course/notes.md",
            "link/index.md",
            "missing/index.md",
            ".git/index.md",
            str(index),
            0,
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                file.write_text(json.dumps({"course": path}))
                archive.course_indexes(ws)
        file.write_text("[]")
        with self.assertRaises(ValueError):
            archive.course_indexes(ws)
        file.unlink()
        file.symlink_to(index)
        with self.assertRaises(ValueError):
            archive.course_indexes(ws)

    def test_archive(self):
        checker = load_checker()
        root = self.root / "source"
        root.mkdir()
        for f in checker.FILES:
            (root / f).write_text(
                checker.START
                + "\n| "
                + " | ".join(checker.REQUIRED)
                + " |\n| --- |\n"
                + checker.END
            )
        pages = root / archive.BRIDGE / "pages"
        pages.mkdir(parents=True)
        (pages / "image.png").write_bytes(b"image")
        dest = self.root / "backup"
        out = self.root / "restore"
        archive.snapshot(root, dest, DAY)
        archive.restore(dest, out)
        self.assertEqual(
            (out / archive.BRIDGE / "pages/image.png").read_bytes(), b"image"
        )
        with self.assertRaises(ValueError):
            archive.restore(dest, out)
        (dest / checker.FILES[0]).write_text("corrupt")
        with self.assertRaises(ValueError):
            archive.restore(dest, self.root / "bad")
        self.assertFalse((self.root / "bad").exists())
