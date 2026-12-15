import tempfile
import unittest
from pathlib import Path

from coach.install import SOURCE, activate, install


class Install(unittest.TestCase):
    def test_lite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            install(root, "lite")
            self.assertEqual(len(list((root / "current/skills").glob("*/SKILL.md"))), 3)
            self.assertFalse((root / "current/coach/store.py").exists())
            with self.assertRaises(ValueError):
                activate(root, "../bad")

    @unittest.skipUnless(
        (SOURCE / "room/dist/CoachRoom.app").exists(), "build desktop first"
    )
    def test_upgrade(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "profile.md").write_text("personal")
            install(root, "lite")
            prev = install(root, "full")
            self.assertTrue((root / "current/coach/store.py").exists())
            self.assertTrue((root / "current/skills/learning-coach/SKILL.md").exists())
            activate(root, Path(prev).name)
            self.assertFalse((root / "current/coach/store.py").exists())
            self.assertEqual((root / "profile.md").read_text(), "personal")

    def test_independent_lite_and_shared_state(self):
        import json
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "user"
            ws = root.parent / "workspace"

            def cli(op, **options):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-E",
                        "-s",
                        "-m",
                        "coach",
                        op,
                        "--home",
                        str(root),
                    ],
                    cwd=root / "current",
                    input=json.dumps(options),
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                return json.loads(proc.stdout)

            install(root, "lite")
            cli("init", path=str(ws))
            catalog = cli(
                "register",
                request="创建英语教练，目标阅读，每天20分钟",
                evidence="test",
            )
            cli(
                "introduce",
                workspace=str(ws),
                day="2027-01-05",
                ledger="面试问答-八股.md",
                ident="A",
                title="topic",
                source="book",
            )
            self.assertEqual(
                cli("schedule", start="2027-01-05T10:00", minutes=20)["total"], 20
            )
            event = dict(
                id="A",
                day="2027-01-05",
                ledger="面试问答-八股.md",
                phase="first_practice",
                reference="a",
                source="book",
                answer="mine",
                question="why",
                judgement="limited",
                gap="detail",
                score=1,
            )
            preview = cli("answer-preview", workspace=str(ws), event=event)
            cli(
                "answer-record",
                workspace=str(ws),
                event=event,
                expected=preview["row_hash"],
            )
            before = cli("catalog")
            self.assertEqual(catalog["name"], "英语")
            self.assertFalse((root / "journal.sqlite").exists())
            self.assertFalse((root / "current/CoachRoom.app").exists())
            self.assertFalse((root / "current/coach/backup.py").exists())
            if (SOURCE / "room/dist/CoachRoom.app").is_dir():
                prior = install(root, "full")
                self.assertEqual(before, cli("catalog"))
                self.assertEqual(
                    cli("review-list", workspace=str(ws))[0]["answer"], "mine"
                )
                self.assertEqual(cli("inbox"), [])
                activate(root, Path(prior).name)
                self.assertEqual(before, cli("catalog"))
                self.assertEqual(
                    cli("review-list", workspace=str(ws))[0]["answer"], "mine"
                )

    def test_modified_release_cannot_be_activated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install(root, "lite")
            version = (root / "current").resolve().name
            (root / "current/coach/catalog.py").write_text("changed")
            with self.assertRaises(ValueError):
                activate(root, version)

    def test_source_cannot_be_relabeled(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                install(Path(tmp), "lite", "999.99.999")
            self.assertFalse((Path(tmp) / "current").exists())

    def test_hidden_extra_profiles_do_not_ship(self):
        from coach.install import ASSETS

        names = [Path(name).name for name in ASSETS if "profiles" in Path(name).parts]
        self.assertEqual(set(names), {"example.md", "TEMPLATE.md"})
