import io
import json
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from coach.archive import digest
from coach.install import SOURCE
from scripts.install_runtime import deploy, unpack
from scripts.package_runtime import build, check_payload


class Offline(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.home = self.root / "state"
        self.version = (SOURCE / "VERSION").read_text().strip()

    def cli(self, op, **data):
        raw = subprocess.run(
            [sys.executable, "-E", "-s", "-m", "coach", op, "--home", str(self.home)],
            input=json.dumps(data),
            cwd=self.home / "current",
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(raw.stdout)

    def test_reproducible_lite(self):
        a = build("lite", self.root)
        original = a.read_bytes()
        self.assertEqual(original, build("lite", self.root).read_bytes())
        with tarfile.open(a) as f:
            self.assertTrue(
                all(
                    member.uid == 0
                    and not member.uname
                    and member.mtime == 0
                    and member.isfile()
                    for member in f
                )
            )
            self.assertFalse(
                any("CoachRoom.app/" in key or "/tests/" in key for key in f.getnames())
            )
        sha = digest(original)
        self.assertIsNone(deploy(a, self.home, sha)["previous"])
        self.assertEqual(deploy(a, self.home, sha)["active"], self.version + "-lite")
        self.assertEqual(self.cli("catalog"), [])
        a.write_bytes(original + b"extra")
        with self.assertRaises(ValueError):
            deploy(a, self.home, sha)
        self.assertEqual(self.cli("catalog"), [])
        self.assertEqual(len(list((self.home / "releases").glob("*-lite"))), 1)

    @unittest.skipUnless(
        (SOURCE / "room/dist/CoachRoom.app").is_dir(), "build desktop first"
    )
    def test_cold_upgrade_and_rollback(self):
        def install(mode):
            archive = build(mode, self.root)
            return deploy(archive, self.home, digest(archive.read_bytes()))

        lite = install("lite")["active"]
        saved = self.cli(
            "register", request="创建英语教练，目标阅读，每天20分钟", evidence="study"
        )
        full = install("full")
        self.assertEqual(Path(full["previous"]).name, lite)
        self.assertEqual(len(self.cli("practice-catalog")), 17)
        self.assertEqual(len(self.cli("catalog")), 1)
        self.assertTrue(saved)
        self.cli("rollback", name=lite)
        self.assertEqual(len(self.cli("catalog")), 1)
        self.assertFalse((self.home / "current/CoachRoom.app").exists())
        broken = self.home / "releases" / full["active"] / "coach/exercises.json"
        broken.write_text("changed")
        with self.assertRaises(subprocess.CalledProcessError):
            self.cli("rollback", name=full["active"])
        self.assertEqual((self.home / "current").resolve().name, lite)
        self.assertEqual(len(self.cli("catalog")), 1)

    def test_bad_paths(self):
        for idx, member in enumerate(
            (
                "../other",
                "a",
                "/absolute",
                "1.0.0-lite/../bad",
                "1.0.0-full/.env",
                "1.0.0-lite/link",
                "1.0.0-full/__pycache__/a.pyc",
            )
        ):
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w:gz") as f:
                item = tarfile.TarInfo(member)
                if member.endswith("/link"):
                    item.type = tarfile.SYMTYPE
                    item.linkname = "../other"
                f.addfile(item)
            with self.assertRaisesRegex(ValueError, "invalid runtime archive member"):
                unpack(buffer.getvalue(), self.root / str(idx))
            self.assertFalse((self.root / "other").exists())

    def test_private_binary(self):
        for text in (
            b"no-export",
            "no-export".encode("utf-16-le"),
            b"/" + b"Users/" + b"test/folder",
        ):
            with self.assertRaisesRegex(ValueError, "restricted"):
                check_payload(
                    "CoachRoom.app/Contents/MacOS/CoachRoom",
                    b"\xcf\xfa\xed\xfe" + text,
                    ["no-export"],
                )
