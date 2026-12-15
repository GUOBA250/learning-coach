import tempfile
import unittest
from pathlib import Path

from coach.operations import change, worker


class Operations(unittest.TestCase):
    def test_sequence(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            ident = change(
                home,
                "proposed",
                "recurring issue",
                rollback="previous",
                touches_rule=True,
            )["id"]
            with self.assertRaises(ValueError):
                change(home, "tested", "no backup", ident)
            with self.assertRaises(ValueError):
                change(home, "backed_up", "copy", ident)
            change(home, "backed_up", "copy", ident, approval="explicit consent")
            for phase in ("tested", "deployed", "observed", "reverted"):
                result = change(home, phase, "evidence", ident)
            self.assertEqual(len(result["history"]), 6)

    def test_idle(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(worker(Path(temp), "demo/test"), [])
