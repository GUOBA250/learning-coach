import tarfile
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.check_public import git, validate
from scripts.release import candidate


class Privacy(unittest.TestCase):
    def test_paths(self):
        for name in (
            "other.md",
            "coach/.private/a.py",
            "coach/../../file.md",
            "packages/profiles/me.md",
            "docs/state.json",
            ".env",
            "coach/.git/config",
            "room/dist/dist.js",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate(name, b"example")

    def test_secrets(self):
        for value in (
            "/" + "Users/" + "private/data",
            "ghp_" + "a" * 40,
            "SECRETEXAMPLE",
            "\0binary",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate("docs/example.md", value.encode(), ["SECRETEXAMPLE"])

    def test_release(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "src"
            source.mkdir()
            history = Path(tmp) / "public.git"
            artifact = Path(tmp) / "v1.tar.gz"
            with chdir(source):
                git("init", "-q", "-b", "main")
                git("config", "user.name", "Developer")
                git("config", "user.email", "dev@example.invalid")
                Path("README.md").write_text("private development history")
                git("add", ".")
                git("commit", "-qm", "local development")
                Path("README.md").write_text("public")
                git("commit", "-am", "final")
                first = candidate("1.0.0", history, artifact)
                self.assertEqual(
                    git("rev-list", "--count", "main", cwd=history).strip(), b"1"
                )
                self.assertEqual(first, candidate("1.0.0", history, artifact))
                with tarfile.open(artifact) as package:
                    self.assertEqual(
                        package.extractfile("learning-coach-1.0.0/README.md").read(),
                        b"public",
                    )
                Path("README.md").write_text("public version two")
                git("commit", "-am", "second")
                with self.assertRaises(ValueError):
                    candidate("1.0.0", history, artifact)
                second = candidate("1.0.1", history, artifact)
                self.assertNotEqual(first["tree"], second["tree"])
                self.assertEqual(
                    git("rev-list", "--count", "main", cwd=history).strip(), b"2"
                )
                self.assertNotIn(
                    b"Developer", git("log", "--format=%an", "main", cwd=history)
                )


class Publication(unittest.TestCase):
    def test_public_destination(self):
        import os
        from unittest.mock import patch

        from scripts.release import public_target

        url = "https://github.com/example/coach.git"
        info = dict(
            full_name="example/coach",
            id=10,
            owner=dict(login="example"),
            private=False,
            visibility="public",
            archived=False,
            fork=False,
            default_branch="main",
            permissions=dict(push=True),
        )
        with patch.dict(os.environ, dict(COACH_PUBLIC_URL=url, COACH_PUBLIC_ID="10")):
            with patch(
                "scripts.release.github", side_effect=[dict(login="example"), info]
            ):
                self.assertEqual(public_target(), url)
            for bad in (
                dict(id=11),
                dict(fork=True),
                dict(private=True),
                dict(visibility="private"),
                dict(owner=dict(login="other")),
                dict(permissions=dict(push=False)),
            ):
                with (
                    patch(
                        "scripts.release.github",
                        side_effect=[dict(login="example"), {**info, **bad}],
                    ),
                    self.assertRaises(ValueError),
                ):
                    public_target()

    def test_local_publish_and_repeat(self):
        import os
        from unittest.mock import patch

        from scripts.release import publish

        with TemporaryDirectory() as folder:
            base = Path(folder)
            remote = base / "test.git"
            history = base / "lineage.git"
            git("init", "--bare", "-q", "-b", "main", str(remote))
            source = base / "dev"
            source.mkdir()
            with (
                chdir(source),
                patch("scripts.release.public_target", return_value=str(remote)),
                patch.dict(os.environ, {"COACH_RELEASE_NOTICE": ""}),
            ):
                git("init", "-q", "-b", "main")
                git("config", "user.name", "Example")
                git("config", "user.email", "example@example.invalid")
                Path("README.md").write_text("demo")
                git("add", ".")
                git("commit", "-qm", "draft")

                def build(version):
                    return candidate(version, history, base / "package.tar.gz")[
                        "commit"
                    ]

                first = build("1.0.0")
                with self.assertRaisesRegex(ValueError, "notify"):
                    publish(history, "1.0.0", first)
                self.assertFalse(git("ls-remote", "--refs", str(remote)))
                with patch.dict(os.environ, {"COACH_RELEASE_NOTICE": "1.0.0"}):
                    self.assertEqual(publish(history, "1.0.0", first), "verified")
                self.assertEqual(publish(history, "1.0.0", first), "verified")
                second = build("1.0.1")
                with self.assertRaisesRegex(ValueError, "notify"):
                    publish(history, "1.0.1", second, major=True)
                self.assertEqual(publish(history, "1.0.1", second), "verified")
                with self.assertRaisesRegex(ValueError, "newest"):
                    publish(history, "1.0.0", first)
                self.assertEqual(
                    git("rev-parse", "main", cwd=remote).decode().strip(), second
                )
                third = build("2.0.0")
                with self.assertRaisesRegex(ValueError, "notify"):
                    publish(history, "2.0.0", third)
                self.assertEqual(
                    git("rev-parse", "main", cwd=remote).decode().strip(), second
                )
