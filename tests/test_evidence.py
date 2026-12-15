from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from coach import bootstrap, evidence
from packages.bridge.bridge import load_checker


class Evidence(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "ledger"
        bootstrap.initialize(self.root)
        self.checker = load_checker()
        self.ledger = self.checker.FILES[0]
        self.algorithm = self.checker.FILES[2]
        for name, key, score, active in [
            (self.ledger, "A", "1", "不适用"),
            (self.algorithm, "B", "-", "是"),
        ]:
            file = self.root / name
            row = f"| {key} | example | 已练 | 待核 | {score} | 2026-12-10 | 2026-12-11 | {active} | {key} | edge | prior |"
            file.write_text(
                file.read_text().replace(
                    self.checker.END, row + "\n" + self.checker.END
                )
            )
        self.event = dict(
            day="2026-12-11",
            id="A",
            ledger=self.ledger,
            phase="independent",
            reference="turn-1",
            question="question",
            answer="original | text\ncontinued",
            source="host turn",
            judgement="based on reply",
            gap="reason missing",
            score=0,
        )
        self.code = {k: v for k, v in self.event.items() if k != "score"}
        self.code.update(
            id="B",
            ledger=self.algorithm,
            full_code=True,
            closed_book=True,
            tested=True,
            correct=True,
            saw_solution=False,
            corrected=False,
            first=False,
            test_evidence="examples and boundary cases passed",
            declaration="closed book",
        )

    def record(self, event):
        preview = evidence.preview(self.root, event)
        return evidence.commit(self.root, event, preview["row_hash"])

    def test_preserves_answer(self):
        preview = evidence.preview(self.root, self.event)
        self.assertFalse((self.root / evidence.FOLDER).exists())
        result = evidence.commit(self.root, self.event, preview["row_hash"])
        self.assertEqual(result["after"]["原评分"], "0")
        self.assertEqual(result["after"]["复测日期"], "2026-12-14")
        self.assertEqual(result["before"]["原评分"], "1")
        self.assertEqual(evidence.pending(self.root)[0]["answer"], self.event["answer"])
        self.assertEqual(
            result, evidence.commit(self.root, self.event, preview["row_hash"])
        )
        self.assertEqual((self.root / self.ledger).read_text().count("LCE:"), 1)

    def test_retry_after_failure(self):
        expected = evidence.preview(self.root, self.event)["row_hash"]
        real = evidence._save

        def fail(root, doc):
            if doc["status"] == "committed":
                raise OSError("simulate interruption")
            real(root, doc)

        with patch.object(evidence, "_save", side_effect=fail):
            with self.assertRaises(OSError):
                evidence.commit(self.root, self.event, expected)
        with self.assertRaises(ValueError):
            evidence.snapshot(self.root, "2026-12-11", "block", "summary", "item")
        evidence.commit(self.root, self.event, expected)
        self.assertEqual((self.root / self.ledger).read_text().count("LCE:"), 1)
        self.assertTrue(
            evidence.snapshot(self.root, "2026-12-11", "block", "summary", "item")
        )
        self.assertFalse(
            evidence.snapshot(self.root, "2026-12-11", "block", "summary", "item")
        )

    def test_does_not_promote_help(self):
        self.record(self.event)
        helped = self.record(
            dict(self.event, phase="assisted", score=2, reference="turn-2")
        )
        self.assertEqual(helped["after"]["原评分"], "0")
        self.assertTrue(evidence.pending(self.root))
        with self.assertRaises(ValueError):
            self.record(dict(self.event, score=2, reference="same-day"))
        done = self.record(dict(self.event, score=2, day="2026-12-14", reference="new"))
        self.assertEqual(done["interval"], 3)
        self.assertFalse(evidence.pending(self.root))

    def test_stale(self):
        expected = evidence.preview(self.root, self.event)["row_hash"]
        file = self.root / self.ledger
        file.write_text(file.read_text().replace("prior", "changed"))
        with self.assertRaises(ValueError):
            evidence.commit(self.root, self.event, expected)
        self.assertNotIn("LCE:", file.read_text())

    def test_exclusions(self):
        for change in (
            dict(fatigue=True),
            dict(invalid_question=True),
            dict(phase="demo"),
            dict(hints=["hint"]),
            dict(answer=""),
            dict(score=True),
            dict(score=2, implementation=True),
        ):
            with self.subTest(case=change), self.assertRaises(ValueError):
                evidence.preview(self.root, dict(self.event, **change))

    def test_algorithm(self):
        for change in (
            dict(saw_solution=True),
            dict(score=2),
            dict(declaration=""),
            dict(test_evidence=""),
        ):
            with self.subTest(case=change), self.assertRaises(ValueError):
                evidence.preview(self.root, dict(self.code, **change))
        result = self.record(
            dict(self.code, complexity_status="unresolved", gap="stack")
        )
        self.assertTrue(result["pending"])
        self.assertEqual(result["after"]["循环"], "否")
        self.assertEqual(result["after"]["原评分"], "-")

    def test_first_attempt(self):
        first = self.record(dict(self.code, first=True, phase="first_practice"))
        self.assertEqual(first["after"]["循环"], "是")
        self.assertEqual(first["after"]["复测日期"], "2026-12-14")
        with self.assertRaises(ValueError):
            self.record(dict(self.code, reference="again"))
        result = self.record(dict(self.code, reference="later", day="2026-12-14"))
        self.assertEqual(result["after"]["循环"], "否")

    def test_partial(self):
        doc = self.record(
            dict(self.event, phase="partial", scope="special case", score=2)
        )
        self.assertEqual(doc["before"]["原评分"], doc["after"]["原评分"])
        self.assertEqual(doc["before"]["最近冷测"], doc["after"]["最近冷测"])

    def test_introduce(self):
        evidence.introduce(
            self.root, "2026-12-11", self.ledger, "BB-NEW", "new", "book, line 1"
        )
        new = self.checker.read_table(self.root / self.ledger)[-1]
        self.assertEqual(new["学习经历"], "未讲")
        self.assertEqual(new["原评分"], "-")
        with self.assertRaises(ValueError):
            evidence.introduce(
                self.root, "2026-12-11", self.ledger, "BB-NEW", "another", "book"
            )
        with self.assertRaises(ValueError):
            self.record(dict(self.event, id="BB-NEW"))

    def test_remediation(self):
        import json
        from uuid import uuid4

        from coach.store import Journal
        from coach.workflow import Classroom
        from tests.test_core import page, turn

        ident = str(uuid4())
        journal = Journal(self.root / "journal.sqlite")
        self.addCleanup(journal.db.close)
        journal.bind("web", page(ident, turn("marker")), "marker")
        room = Classroom(self.root, journal)
        start = lambda: evidence.review_lesson(
            room, self.root, "web", self.ledger, 20, "review"
        )
        self.assertEqual(start()["status"], "no_gaps")
        self.record(self.event)
        state = start()
        self.assertNotIn("turn-1", state["prompt"])
        segment = state["task"]["segment_id"]
        response = dict(
            protocol=2,
            segment_id=segment,
            task_id=state["task"]["task_id"],
            kind="finish",
            items=[
                dict(
                    id="A",
                    outcome="explained",
                    answer="",
                    hints=[],
                    gap="",
                    next_step="retest",
                )
            ],
        )
        room.sync(
            segment,
            [
                page(
                    ident, turn("教学结束", json.dumps(response)), turn(state["prompt"])
                )
            ],
            True,
        )
        room.import_lesson(segment, "2026-12-11", "2026-12-14")
        self.assertFalse(evidence.pending(self.root))
        self.assertEqual(
            self.checker.read_table(self.root / self.ledger)[0]["原评分"], "0"
        )
