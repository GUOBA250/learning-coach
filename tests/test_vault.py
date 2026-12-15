import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from coach import backup, bootstrap, evidence, runner, vault
from coach.__main__ import run


class SimulatedPrivateRepo:
    def __init__(self):
        self.info = dict(
            id=7,
            full_name="demo/saves",
            private=True,
            visibility="private",
            fork=False,
            archived=False,
            owner=dict(login="demo"),
        )
        self.files = {}
        self.calls = []
        self.offline = False
        self.lose_response = False
        self.corrupt = False
        self.switch = False

    def __call__(self, *args, body=None):
        self.calls.append(args)
        if self.offline:
            raise OSError("offline")
        endpoint = args[0]
        if endpoint == "user":
            return b'{"login":"demo"}'
        if endpoint == "repos/demo/saves":
            return json.dumps(self.info).encode()
        if endpoint == "repos/demo/saves/contents":
            if self.switch:
                self.info.update(visibility="public", private=False)
            return json.dumps([dict(name=k) for k in self.files]).encode()
        if endpoint.startswith("repos/demo/saves/contents/"):
            if self.corrupt:
                return b"bad"
            return self.files[endpoint.split("/")[-1]]
        if args[:2] == ("-X", "PUT"):
            key = args[2].split("/")[-1]
            if key in self.files:
                raise AssertionError("duplicate upload")
            self.files[key] = base64.b64decode(json.loads(body)["content"])
            if self.lose_response:
                self.lose_response = False
                raise OSError("dropped response")
            return b"{}"
        if args[:3] == ("-X", "POST", "user/repos"):
            assert json.loads(body)["private"] is True
            return b"{}"
        raise AssertionError(args)


class Vault(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "home"
        self.ws = self.root / "ws"
        bootstrap.initialize(self.ws)
        self.api = SimulatedPrivateRepo()
        fake = patch.object(backup.Github, "call", self.api)
        fake.start()
        self.addCleanup(fake.stop)
        self.repo = "demo/saves"
        self.day = dict(
            workspace=str(self.ws),
            day="2027-01-08",
            reference="closed",
            summary="day",
            next_action="review",
            closed=True,
        )
        self.ledger = backup.load_checker().FILES[0]

    def enroll(self):
        return run(
            "enroll-backup",
            dict(
                workspace=str(self.ws),
                repo=self.repo,
                excluded=["local-only"],
                create=True,
            ),
            self.home,
        )

    def finish(self, **changes):
        return run("close-day", {**self.day, **changes}, self.home)

    def test_close_offline_without_remote(self):
        with self.assertRaises(ValueError):
            self.finish(closed=False)
        event = self.finish()
        self.assertEqual(event["remote"], "not_configured")
        self.assertFalse(self.api.calls)
        self.assertEqual(event["weekly"]["status"], "recorded")
        second = self.finish()
        self.assertEqual(second["weekly"]["status"], "already_reported")
        self.assertEqual(second["closure"], "already_saved")
        self.assertEqual(event["snapshot"], second["snapshot"])

    def _enable_background(self):
        self.enroll()
        stub = self.root / "gh"
        stub.write_text("test fixture")
        stub.chmod(0o700)
        for mock in (
            patch.object(
                runner,
                "_release",
                return_value=Path(runner.__file__).resolve().parents[1],
            ),
            patch.object(runner.shutil, "which", return_value=str(stub)),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.assertTrue(
            run("backup-mode", dict(repo=self.repo, enabled=True), self.home)["enabled"]
        )
        return stub

    def test_background_is_explicit_and_local_status_never_sends(self):
        self.assertEqual(
            run("backup-status", {}, self.home), dict(enrolled=False, enabled=False)
        )
        self.enroll()
        self.finish()
        calls = len(self.api.calls)
        self.assertIsNone(runner.after(self.home, self.ws))
        report = run("backup-status", {}, self.home)
        self.assertFalse(report["enabled"])
        self.assertEqual(report["ready"], 1)
        self.assertNotIn("body", report)
        self.assertEqual(calls, len(self.api.calls))

    def test_automatic_dispatch_and_offline_relaunch(self):
        stub = self._enable_background()
        with patch.object(runner.subprocess, "Popen") as child:
            self.assertEqual(runner.after(self.home, self.ws), "idle")
            self.assertEqual(runner.after(self.home, self.root), "different_workspace")
            child.assert_not_called()
            result = self.finish()
            self.assertEqual(result["backup_worker"], "started")
            child.assert_called_once()
            self.assertEqual(
                child.call_args.kwargs["env"]["PATH"].split(":")[0], str(stub.parent)
            )
            self.assertNotIn("GH_TOKEN", child.call_args.kwargs["env"])
            with runner._guard(self.home):
                self.assertEqual(runner.once(self.home, self.repo), [])
                self.assertEqual(runner.after(self.home, self.ws), "working")
            self.api.offline = True
            self.assertEqual(runner.once(self.home, self.repo), ["pending"])
            self.assertEqual(runner.after(self.home, self.ws), "waiting")
            self.api.offline = False
            with patch.object(
                runner.time,
                "time",
                return_value=runner.status(self.home)["retry_at"] + 1,
            ):
                self.assertEqual(runner.after(self.home, self.ws), "started")
                self.assertEqual(runner.once(self.home, self.repo), [result["key"]])
            self.assertEqual(runner.after(self.home, self.ws), "idle")
            self.assertEqual(runner.status(self.home)["key"], result["key"])
            self.assertTrue(runner.status(self.home, now=10**11)["verify_due"])
            self.assertEqual(len(self.api.files), 1)

    def test_changed_executable_and_disabling_keep_queued_files(self):
        stub = self._enable_background()
        stub.write_text("modified")
        with patch.object(runner.subprocess, "Popen") as child:
            self.assertEqual(self.finish()["backup_worker"], "review_required")
            child.assert_not_called()
        with self.assertRaises(ValueError):
            runner.once(self.home, self.repo)
        self.api.offline = True
        self.assertFalse(
            run("backup-mode", dict(repo=self.repo, enabled=False), self.home)[
                "enabled"
            ]
        )
        self.assertEqual(runner.once(self.home, self.repo), [])
        self.assertEqual(runner.status(self.home)["ready"], 1)
        self.assertFalse(self.api.files)

    def test_on_use_work_checks_origin_and_does_not_trigger_on_rest(self):
        self._enable_background()
        self.api.offline = True
        run(
            "register",
            dict(request="创建英语教练，目标读写，每天30分钟", evidence="sample"),
            self.home,
        )
        with patch.object(runner.subprocess, "Popen") as child:
            self.finish()
            child.reset_mock()
            opts = dict(start="2027-01-08T10:00", minutes=25, workspace=str(self.ws))
            self.assertEqual(
                run("study", dict(opts, rest=True), self.home)["action"], "stop"
            )
            child.assert_not_called()
            self.assertEqual(run("study", opts, self.home)["backup_worker"], "started")
            child.assert_called_once()

    def test_retry_lost_receipt_and_weekly_restore(self):
        self.enroll()
        self.api.offline = True
        (self.ws / "学习配置").mkdir()
        (self.ws / "学习配置" / "private.md").write_text("local-only")
        stored = self.finish()
        self.assertEqual(stored["remote"], "queued")
        self.assertIn("1 份待重试", stored["weekly"]["report"])
        self.assertTrue(
            (Path(stored["snapshot"]) / "workspace/学习配置/private.md").is_file()
        )
        self.assertEqual(vault.process(self.home, now=10), ["pending"])
        self.api.offline = False
        self.api.lose_response = True
        self.assertFalse(vault.process(self.home, now=39))
        self.assertEqual(vault.process(self.home, now=40), ["pending"])
        key = stored["key"]
        self.assertFalse((self.home / "verified" / key).exists())
        self.assertEqual(vault.process(self.home, now=101), [key])
        self.assertEqual(len(self.api.files), 1)
        self.assertEqual(
            set(json.loads(self.api.files[key])["files"]),
            set(backup.load_checker().FILES),
        )
        self.assertEqual(self.finish()["remote"], "unchanged")
        self.api.calls.clear()
        self.assertFalse(vault.process(self.home, now=102))
        self.assertFalse(self.api.calls)
        self.assertEqual(
            vault.process(self.home, now=102 + backup.CHECK_INTERVAL), ["restored"]
        )
        copy = self.root / "copy"
        self.assertEqual(vault.fetch(self.home, key, copy), stored["counts"])
        self.assertEqual(
            (self.ws / self.ledger).read_bytes(), (copy / self.ledger).read_bytes()
        )
        with self.assertRaises(ValueError):
            vault.fetch(self.home, key, self.ws)
        self.api.corrupt = True
        self.assertEqual(
            vault.process(self.home, now=103 + 2 * backup.CHECK_INTERVAL),
            ["check_failed"],
        )
        self.assertFalse(vault.process(self.home, now=104 + 2 * backup.CHECK_INTERVAL))

    def test_credentials_and_local_only_material_never_leave(self):
        self.enroll()
        p = self.ws / self.ledger
        original = p.read_text()
        for i, extra in enumerate(
            [
                "local-only",
                "github_" + "pat_" + "x" * 34,
                "authorization: Bearer sensitive-value",
            ]
        ):
            p.write_text(original + "\n" + extra)
            self.assertEqual(self.finish(reference=str(i))["remote"], "review_required")
        self.assertFalse(self.api.files)
        self.assertFalse(list((self.home / "outbox").glob("*.json")))

    def test_destination_pinned_and_last_second_visibility(self):
        self.enroll()
        self.finish()
        with self.assertRaises(ValueError):
            vault.process(self.home, "demo/other")
        self.api.info.update(id=8)
        self.assertEqual(vault.process(self.home, now=10), ["pending"])
        self.api.info.update(id=7)
        self.api.switch = True
        self.assertEqual(vault.process(self.home, now=40), ["pending"])
        self.assertFalse(self.api.files)
        self.assertFalse(list((self.home / "verified").glob("*.json")))

    def test_local_queue_cannot_move_to_different_remote(self):
        self.enroll()
        record = self.finish()
        job = self.home / "outbox" / record["key"]
        state = json.loads(job.read_bytes())
        state["repo"] = "demo/other"
        job.write_text(json.dumps(state))
        self.api.calls.clear()
        self.assertEqual(vault.process(self.home), ["blocked"])
        self.assertFalse(self.api.calls)
        self.assertTrue(job.exists())

    def test_multiple_versions_restore_original_evidence(self):
        self.enroll()
        original = self.finish()
        vault.process(self.home, now=1)
        evidence.introduce(self.ws, "2027-01-11", self.ledger, "T1", "topic", "book")
        event = dict(
            id="T1",
            day="2027-01-11",
            ledger=self.ledger,
            phase="first_practice",
            reference="a",
            source="book",
            answer="first attempt",
            question="why",
            judgement="limited",
            gap="detail",
            score=1,
        )
        evidence.commit(self.ws, event, evidence.preview(self.ws, event)["row_hash"])
        updated = self.finish(day="2027-01-11", reference="new")
        self.assertNotEqual(original["key"], updated["key"])
        self.assertEqual(vault.process(self.home, now=2), [updated["key"]])
        self.assertEqual(
            vault.fetch(self.home, original["key"], self.root / "one")[self.ledger], 0
        )
        self.assertEqual(
            vault.fetch(self.home, updated["key"], self.root / "two")[self.ledger], 1
        )
        self.assertEqual(
            evidence.pending(self.root / "two")[0]["answer"], "first attempt"
        )

    def test_corrupt_remote_no_receipt_or_overwrite(self):
        self.enroll()
        self.api.corrupt = True
        record = self.finish()
        self.assertEqual(vault.process(self.home, now=1), ["pending"])
        self.assertTrue((self.home / "outbox" / record["key"]).is_file())
        self.assertFalse((self.home / "verified" / record["key"]).exists())
        self.assertEqual(len(self.api.files), 1)

    def test_reject_extra_files_or_partial_restore(self):
        for name in ("../leak", "AGENTS.md", "settings.json", self.ledger):
            target = self.root / "bad"
            payload = json.dumps(
                dict(version=1, files={name: ""}, hashes={name: backup.digest(b"")})
            )
            with self.assertRaises(ValueError):
                backup.recover(payload, target)
            self.assertFalse(target.exists())

    def add_course(
        self, local_only=False, goal="practice", strategy="fullstack", revision=0
    ):
        return run(
            "register",
            dict(
                definition=dict(
                    course=dict(name="web", goal=goal, minutes=20, strategy=strategy),
                    route="private-route",
                    source="local-only",
                    hook="secret-hook",
                    local_only=local_only,
                ),
                evidence="test",
                approval="fixture",
                revision=revision,
            ),
            self.home,
        )

    def include_course(self):
        return run(
            "enroll-backup",
            dict(
                workspace=str(self.ws),
                repo=self.repo,
                excluded=["local-only"],
                courses=["web"],
            ),
            self.home,
        )

    def test_restore_opted_in_course_no_transcripts_or_execution(self):
        self.add_course()
        self.include_course()
        evidence.introduce(self.ws, self.day["day"], self.ledger, "A", "item", "doc")
        event = dict(
            course="web",
            reference="trial",
            id="A",
            ledger=self.ledger,
            score=1,
            phase="first_practice",
            day=self.day["day"],
            question="why",
            answer="answer",
            gap="condition",
            source="example",
            judgement="limited",
        )
        preview = evidence.preview(self.ws, event)
        run(
            "answer-record",
            dict(workspace=str(self.ws), event=event, expected=preview["row_hash"]),
            self.home,
        )
        run(
            "measure",
            dict(
                course="web",
                source={"reference": "trial"},
                workspace=self.ws,
                dimensions={
                    "表达": {"outcome": "partial", "reason": "incomplete response"}
                },
            ),
            self.home,
        )
        stored = self.finish()
        key = stored["key"]
        self.assertEqual(vault.process(self.home, now=2), [key])
        data = self.api.files[key]
        for secret in (
            b"local-only",
            b"private-route",
            b"secret-hook",
            b"journal.sqlite",
        ):
            self.assertNotIn(secret, data)
        target = self.root / "copy"
        self.assertEqual(vault.fetch(self.home, key, target), stored["counts"])
        recovered = target / ".learning-coach-restored"
        [definition] = run("catalog", {}, recovered)
        self.assertTrue(definition["local_only"])
        self.assertFalse(definition["hook"])
        self.assertTrue(
            run("recall", dict(subject="web", today=self.day["day"]), recovered)
        )
        self.assertFalse(run("inbox", {}, recovered))
        scores = run(
            "dimensions",
            dict(course="web", day=self.day["day"], workspace=target),
            recovered,
        )
        self.assertEqual(scores["observations"], 1)
        self.assertEqual(scores["dimensions"]["表达"]["independent"], "待测")
        payload = json.loads(data)
        payload["state"]["definitions"][0]["route"] = "wrong"
        with self.assertRaises(ValueError):
            backup.rehearse(json.dumps(payload).encode())

    def test_local_policy_rechecked_before_transfer(self):
        self.add_course(local_only=True)
        with self.assertRaises(ValueError):
            self.include_course()
        self.add_course(strategy="exam", revision=1)
        with self.assertRaises(ValueError):
            self.include_course()
        self.assertFalse(self.api.calls)
        self.add_course(revision=2)
        self.include_course()
        self.assertEqual(self.finish()["remote"], "queued")
        self.add_course(local_only=True, revision=3)
        self.assertEqual(vault.process(self.home, now=1), ["blocked"])
        self.assertFalse(self.api.files)

    def test_projection_exclusions_are_enforced(self):
        self.add_course(goal="local-only")
        self.include_course()
        self.assertEqual(self.finish()["remote"], "review_required")
        self.assertFalse(self.api.files)

    def test_new_machine_find_and_trial_restore(self):
        self.enroll()
        key = self.finish()["key"]
        vault.process(self.home, now=1)
        clean = self.root / "new"
        clean.mkdir()
        vault.enroll(clean, self.ws, self.repo, ["local-only"])
        self.assertEqual(
            run("backup-versions", {}, clean), [dict(key=key, last_local_check=None)]
        )
        result = run("backup-versions", dict(key=key), clean)
        self.assertTrue(result["restored"])
        self.assertEqual(result["files"], 3)
        self.assertFalse((clean / "verified").exists())
        self.api.corrupt = True
        with self.assertRaises(ValueError):
            run("backup-versions", dict(key=key), clean)
