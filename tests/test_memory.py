import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from coach.__main__ import run
from coach.store import Journal


class Memory(unittest.TestCase):
    day = "2027-02-02"

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.base = dict(
            scope="subject",
            subject="A",
            name="method",
            value="A-only",
            source="student turn",
            verified=self.day,
            confidence=0.9,
        )
        self.first = self.call("remember", **self.base)
        self.transfer = dict(
            target="B",
            source_id=self.first,
            day=self.day,
            method="compare steps",
            relation="procedure",
            evidence="variant worked",
        )

    def call(self, action, **options):
        return run(action, options, self.home)

    def test_scoped_reuse(self):
        self.assertFalse(self.call("recall", subject="B", today=self.day))
        trial = self.call("share-method", **self.transfer)
        result = self.call(
            "lesson-context", subject="B", today=self.day, trials=[trial]
        )
        self.assertNotIn("A-only", str(result))
        self.assertIn("compare steps", result[0])
        with self.assertRaises(ValueError):
            self.call("lesson-context", subject="B", today=self.day, ids=[self.first])
        self.call(
            "trial-outcome",
            trial=trial,
            helped=False,
            evidence="failed check",
            day=self.day,
        )
        self.assertFalse(self.call("suggestions", subject="B", today=self.day))

    def test_insufficient(self):
        with self.assertRaises(ValueError):
            self.call("share-method", **dict(self.transfer, relation=""))
        with self.assertRaises(ValueError):
            self.call(
                "share-method", **dict(self.transfer, method="teacher@example.org")
            )

    def test_revision_invalidates_trial(self):
        self.call("share-method", **self.transfer)
        self.call("remember", **dict(self.base, value="new"))
        self.assertFalse(self.call("suggestions", subject="B", today=self.day))
        history = self.call("memory-history", subject="A", name="method")
        self.assertEqual([e["value"] for e in history], ["A-only", "new"])

    def test_global_lock(self):
        rule = dict(self.base, scope="global", subject="*", locked=True)
        self.call("remember", **rule)
        with self.assertRaises(ValueError):
            self.call("remember", **dict(self.base, scope="topic"))
        with self.assertRaises(ValueError):
            self.call("remember", **dict(rule, approval="  "))
        self.call(
            "remember", **dict(rule, approval="user confirmation", value="approved")
        )
        self.assertEqual(
            self.call("recall", subject="A", today=self.day)[0]["value"], "approved"
        )

    def test_expired(self):
        self.call("remember", **dict(self.base, expires=self.day, locked=True))
        self.assertFalse(self.call("recall", subject="A", today="2027-02-03"))
        self.call("remember", **dict(self.base, verified="2027-02-03"))
        result = self.call("recall", subject="A", today="2027-03-03")
        self.assertLess(result[0]["weight"], 0.9)
        self.assertEqual(result[0]["locked"], 0)

    def test_migrate(self):
        path = self.home / "journal.sqlite"
        db = sqlite3.connect(path)
        db.executescript(
            "drop table transfer;drop table transfer_result;pragma user_version=1;"
        )
        db.close()
        self.assertEqual(
            self.call("recall", subject="A", today=self.day)[0]["value"], "A-only"
        )
        copy = next(self.home.glob("*.bak"))
        original = sqlite3.connect(copy)
        self.addCleanup(original.close)
        self.assertEqual(original.execute("pragma user_version").fetchone()[0], 1)
        self.assertEqual(
            original.execute("select count(*) from memory").fetchone()[0], 1
        )

    def test_newer_database(self):
        path = self.home / "other.sqlite"
        db = sqlite3.connect(path)
        db.execute("pragma user_version=100")
        db.close()
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            Journal(path)
        self.assertEqual(before, path.read_bytes())
