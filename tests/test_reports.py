import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from coach import bootstrap, evidence
from coach.__main__ import run
from packages.bridge.bridge import load_checker


class WeeklyReport(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.home = self.base / "state"
        self.ledger = self.base / "workspace"
        bootstrap.initialize(self.ledger)
        checker = load_checker()
        name = checker.FILES[0]
        evidence.introduce(self.ledger, "2027-01-04", name, "A", "example", "book")
        self.event = dict(
            day="2027-01-04",
            id="A",
            ledger=name,
            phase="first_practice",
            reference="1",
            question="q",
            answer="original",
            source="raw",
            judgement="gap",
            score=1,
            gap="mechanism",
        )
        self.save(self.event)
        self.save(
            dict(
                self.event,
                phase="independent",
                reference="2",
                day="2027-01-05",
                score=0,
            )
        )
        self.save(
            dict(self.event, phase="assisted", reference="3", day="2027-01-05", score=2)
        )

    def save(self, e):
        expected = evidence.preview(self.ledger, e)["row_hash"]
        evidence.commit(self.ledger, e, expected)

    def weekly(self, **overrides):
        return run(
            "weekly",
            dict({"workspace": str(self.ledger), "day": "2027-01-08"}, **overrides),
            self.home,
        )

    def test_actual_evidence(self):
        result = self.weekly()
        self.assertEqual(result["status"], "preview")
        self.assertEqual(
            result["summary"]["outcomes"], {"当堂练习": 1, "独立未过": 1, "辅导练习": 1}
        )
        self.assertEqual(result["summary"]["signals"][0]["sources"], ["1", "2"])
        self.assertNotIn("original", result["report"])
        self.assertIn("A（mechanism）", result["report"])
        self.assertIn("2027-01-06 到期", result["report"])
        self.save(
            dict(
                self.event,
                phase="independent",
                day="2027-01-06",
                score=2,
                reference="4",
            )
        )
        self.assertFalse(self.weekly()["summary"]["signals"])
        self.assertFalse(self.weekly()["summary"]["gaps"])

    def test_idempotent(self):
        self.assertEqual(self.weekly(closed=False, commit=True)["status"], "not_due")
        self.assertEqual(
            self.weekly(closed=True, commit=True, day="2027-01-07")["status"], "not_due"
        )
        self.assertEqual(self.weekly(closed=True, commit=True)["status"], "recorded")
        self.assertEqual(
            self.weekly(closed=True, commit=True)["status"], "already_reported"
        )

    def test_proposal_is_not_delivery(self):
        with patch("coach.operations.datetime") as dt:
            dt.now.return_value = datetime(2027, 1, 4, tzinfo=timezone.utc)
            run(
                "change",
                dict(stage="proposed", evidence="trial", rollback="prior"),
                self.home,
            )
        result = self.weekly()
        self.assertIn("提议「trial」", result["report"])
        self.assertNotIn("部署", result["report"])

    def test_conflict(self):
        path = self.ledger / self.event["ledger"]
        path.write_text(path.read_text().replace("LCE:", "changed:"))
        with self.assertRaises(ValueError):
            self.weekly()

    def test_excludes_wrong_week(self):
        self.assertFalse(self.weekly(day="2027-01-15")["summary"]["outcomes"])

    def test_delayed_import_counts_for_study_week_only(self):
        folder = self.home / "lessons"
        folder.mkdir(parents=True)
        lesson = dict(
            status="imported",
            study_day="2027-01-07",
            imported_at="2027-01-12T00:00:00+00:00",
            task=dict(subject="english", task_id="class"),
            workspace=str(self.ledger),
            receipt=dict(
                items=[dict(outcome="explained"), dict(outcome="not_started")]
            ),
        )
        (folder / "class.json").write_text(json.dumps(lesson))
        self.assertIn("english 1 次", self.weekly()["report"])
        self.assertFalse(self.weekly(day="2027-01-15")["summary"]["lessons"])
        lesson["workspace"] = str(self.base / "elsewhere")
        (folder / "class.json").write_text(json.dumps(lesson))
        self.assertFalse(self.weekly()["summary"]["lessons"])

    def test_altered_answer_rejected(self):
        saved = next((self.ledger / evidence.FOLDER).glob("*.json"))
        doc = json.loads(saved.read_bytes())
        doc["event"]["answer"] = "rewritten"
        saved.write_text(json.dumps(doc))
        with self.assertRaises(ValueError):
            self.weekly()

    def test_later_answers_do_not_invalidate_prior_week(self):
        saved = self.weekly(closed=True, commit=True)
        self.save(
            dict(
                self.event,
                day="2027-01-11",
                phase="independent",
                score=2,
                reference="next",
            )
        )
        prior = self.weekly()
        self.assertEqual(prior["summary"]["outcomes"], saved["summary"]["outcomes"])
        self.assertEqual(prior["summary"]["due"], saved["summary"]["due"])
        self.assertEqual(
            run("saved-report", {"day": "2027-01-08"}, self.home)["report"],
            saved["report"],
        )
        self.assertEqual(
            run("saved-report", {"day": "2027-01-15"}, self.home)["status"], "missing"
        )
        self.assertEqual(
            self.weekly(day="2027-01-15")["summary"]["outcomes"], {"独立通过": 1}
        )
