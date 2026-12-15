import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from coach import backup


class BackupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.name = "学习配置/demo.md"
        file = self.root / self.name
        file.parent.mkdir()
        file.write_text("example")
        self.approved = {self.name: backup.digest(file.read_bytes())}
        (self.root / "manifest.json").write_text(json.dumps({"hashes": self.approved}))
        self.data = backup.export(self.root, self.approved)

    def test_restore(self):
        backup.recover(self.data, self.root / "copy")
        self.assertEqual((self.root / "copy" / self.name).read_text(), "example")

    def test_local_only(self):
        for path in ("../test", ".learning-coach-bridge/config.json", "index.md"):
            with self.assertRaises(ValueError):
                backup.export(self.root, {path: "unknown"})

    def test_updated(self):
        (self.root / self.name).write_text("different")
        with self.assertRaises(ValueError):
            backup.export(self.root, self.approved)

    def test_retry(self):
        queue = self.root / "jobs"
        job = backup.enqueue(queue, self.data, "tester/backup", 42)
        backup.enqueue(queue, self.data, "tester/backup", 42)
        remote = Mock(repo="tester/backup", identity=42)
        remote.sync.side_effect = [OSError(), job.name]
        self.assertEqual(backup.drain(queue, remote, 0), ["pending"])
        self.assertEqual(backup.drain(queue, remote, 15), [])
        self.assertEqual(backup.drain(queue, remote, 30), [job.name])
        self.assertTrue(
            json.loads((self.root / "verified" / job.name).read_bytes())["restored"]
        )
        self.assertFalse(list(queue.iterdir()))

    def test_private(self):
        remote = backup.Github("tester/backup")
        remote.call = Mock(side_effect=[b'{"private":false}', b'{"login":"tester"}'])
        with self.assertRaises(ValueError):
            remote.sync(self.data)
        self.assertEqual(remote.call.call_count, 2)

    def test_remote_roundtrip(self):
        remote = backup.Github("tester/backup")
        verify = [
            b'{"id":42,"fork":false,"archived":false,"private":true,"visibility":"private","full_name":"tester/backup","owner":{"login":"tester"}}',
            b'{"login":"tester"}',
        ]
        remote.call = Mock(
            side_effect=[*verify, b"[]", *verify, b"{}", *verify, self.data]
        )
        self.assertEqual(remote.sync(self.data), backup.digest(self.data) + ".json")

    def test_long_history_and_truncation(self):
        remote = backup.Github("tester/backup")
        meta = dict(
            id=42,
            fork=False,
            archived=False,
            private=True,
            visibility="private",
            full_name="tester/backup",
            owner={"login": "tester"},
            default_branch="main",
        )
        verify = [
            json.dumps(meta).encode(),
            b'{"login":"tester"}',
            json.dumps([{"name": "ignored"}] * 1000).encode(),
        ]
        key = backup.digest(self.data) + ".json"
        tree = dict(
            truncated=False,
            tree=[dict(type="blob", path=key), dict(type="blob", path="unrelated")],
        )
        remote.call = Mock(side_effect=[*verify, json.dumps(tree).encode()])
        self.assertEqual(remote.keys(), [key])
        self.assertIn("git/trees/main", remote.call.call_args.args[0])
        tree["truncated"] = True
        remote.call = Mock(side_effect=[*verify, json.dumps(tree).encode()])
        with self.assertRaises(ValueError):
            remote.keys()
