"""JSON interface used by the local host. No network calls unless explicitly requested."""

import argparse
import json
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

from packages.bridge.bridge import BridgeError

from . import (
    adaptation,
    assessment,
    continuity,
    entry,
    evidence,
    improvements,
    install,
    local,
    materials,
    memory,
    migration,
    native,
    operations,
    practice,
    recovery,
    retrospective,
    runner,
    session,
    subject,
    vault,
)
from .catalog import Catalog
from .store import Journal
from .workflow import Classroom


def actions(home):
    practice_root = practice.managed_root(home)

    def room_path(explicit):
        return practice.snapshot_root(home, explicit)

    def preview(**data):
        task = session.prepare(**data)
        return {"task": task, "prompt": session.prompt(task), "status": "preview"}

    def check_origin(event, workspace=None):
        if not event["reference"].startswith("LC-INDEPENDENT/"):
            return
        journal = Journal(home / "journal.sqlite")
        try:
            Classroom(home, journal).check_origin(event, workspace)
        finally:
            journal.db.close()

    def course_record(**data):
        check_origin(dict(data, id=data["topic"]))
        return subject.manual(home, **data)

    def record(workspace, event, expected, course=None, root=practice_root):
        catalog = Catalog(home)
        if event.get("course"):
            if course and course != event["course"]:
                raise ValueError("attempt belongs to a different course")
            course = event["course"]
        if event.get("reference", "").startswith("LCROOM/"):
            assessment.verify_room_event(home, root, workspace, event)
        if course and catalog.get(course).course.strategy != "fullstack":
            raise ValueError("wrong course for these ledgers")
        if not course:
            candidates = {
                entry.course.name
                for entry in catalog.list()
                if entry.course.strategy == "fullstack" and not entry.course.done
            }
            if len(candidates) == 1:
                course = candidates.pop()
        check_origin(event, workspace)
        result = evidence.commit(workspace, event, expected)
        if course:
            journal = Journal(home / "journal.sqlite")
            try:
                memory.capture_attempt(journal, course, result)
            finally:
                journal.db.close()
        return result

    def study(**options):
        journal = Journal(home / "journal.sqlite")
        try:
            result = entry.guided(Classroom(home, journal), practice_root, **options)
        finally:
            journal.db.close()
        if options.get("workspace") and result["action"] != "stop":
            worker = runner.after(home, options["workspace"])
            if worker:
                result["backup_worker"] = worker
        return result

    return {
        **local.actions(home),
        "course-record": course_record,
        "study": study,
        "migration-diff": migration.compare,
        "migration-rehearse": lambda practice=None, **data: migration.prepare(
            home, practice=room_path(practice), **data
        ),
        "migration-check": lambda practice=None, **data: migration.check(
            home, practice=room_path(practice), **data
        ),
        "answer-record": record,
        "improvements": lambda **data: improvements.monitor(home, **data),
        "prepare": preview,
        "practice-catalog": practice.catalog,
        "practice-review": lambda root=practice_root, **data: assessment.room_attempt(
            home, root, **data
        ),
        "prepare-practice": lambda root=practice_root, **data: practice.prepare(
            root=root, **data
        ),
        "practice-view": lambda root=practice_root, **data: practice.view(
            root=root, **data
        ),
        "practice-action": lambda root=practice_root, **data: practice.action(
            root=root, **data
        ),
        "pending": lambda root=practice_root: practice.pending(root, home),
        "ack": lambda id, evidence, root=practice_root, status="delivered": (
            practice.acknowledge(root, home, id, evidence, status)
        ),
        "worker-config": lambda repo: operations.worker_config(home, repo),
        "backup-mode": lambda **data: runner.configure(home, **data),
        "backup-status": lambda: runner.status(home),
        "bundle": lambda workspace, target, today, practice=None: recovery.bundle(
            Path(workspace),
            home,
            Path(target),
            date.fromisoformat(today),
            room_path(practice),
        ),
        "recover": lambda source, target: recovery.recover(Path(source), Path(target)),
        "install": lambda **options: install.install(home, **options),
        "enroll-backup": lambda **data: vault.enroll(home, **data),
        "queue-backup": lambda **data: vault.queue(home, **data),
        "fetch-backup": lambda **data: vault.fetch(home, **data),
        "backup-versions": lambda **data: vault.versions(home, **data),
        "retry-backup": lambda repo: operations.worker(home, repo),
    }


def journal_actions(home, journal):
    classroom = Classroom(home, journal)

    def begin(course, context=None, **options):
        entry = Catalog(home).get(course)
        if context:
            if set(context) - {"day", "ids", "trials"} or "profile" in options:
                raise ValueError("select one verified context")
            options["profile"] = memory.context(
                journal,
                course,
                date.fromisoformat(context["day"]),
                context.get("ids", ()),
                context.get("trials", ()),
            )
        return classroom.start(**entry.prepare(**options))

    def remember(verified, expires=None, **options):
        return journal.remember(
            **options,
            verified=date.fromisoformat(verified),
            expires=date.fromisoformat(expires) if expires else None,
        )

    def bind(subject, **kwargs):
        return native.bind(classroom, subject, **kwargs)

    def close_day(**data):
        def on_close():
            return retrospective.weekly(
                home, journal, data["workspace"], data["day"], closed=True, commit=True
            )

        data["practice"] = practice.snapshot_root(home, data.get("practice"))
        result = vault.close_day(home, on_close=on_close, **data)
        if result["remote"] in ("queued", "unchanged"):
            worker = runner.after(home, data["workspace"])
            if worker:
                result["backup_worker"] = worker
        return result

    return {
        "measure": lambda **data: assessment.record(classroom, **data),
        "dimensions": lambda **data: assessment.summary(classroom, **data),
        "observe": lambda **data: adaptation.observe(classroom, **data),
        "attach-resource": lambda **data: materials.attach(classroom, **data),
        "resource-requests": lambda segment_id: materials.requests(
            classroom, segment_id
        ),
        "claim-resource": lambda **data: materials.claim(classroom, **data),
        "read-request": lambda segment_id: native.read_request(classroom, segment_id),
        "evidence": lambda segment_id: native.evidence(classroom, segment_id),
        "migrate-routes": lambda **data: native.migrate_routes(classroom, **data),
        "review": lambda **options: evidence.review_lesson(classroom, **options),
        "bind": bind,
        "detach": lambda: continuity.detach(classroom),
        "inbox": lambda: continuity.pending(classroom),
        "claim": lambda segment_id: continuity.dispatch(classroom, segment_id),
        "cancel": lambda segment_id, reason: continuity.cancel(
            classroom, segment_id, reason
        ),
        "resume": lambda **options: continuity.resume(classroom, **options),
        "route": lambda subject: journal.route(classroom.route_key(subject)),
        "begin": begin,
        "start": classroom.start,
        "status": lambda segment_id: classroom.read(segment_id),
        "sync": classroom.sync,
        "import-lesson": classroom.import_lesson,
        "verify-independent": classroom.verify_independent,
        "recall": lambda subject, today: journal.recall(
            subject, date.fromisoformat(today)
        ),
        "remember": remember,
        "memory-history": lambda **data: memory.history(journal, **data),
        "share-method": lambda **data: memory.share(journal, **data),
        "trial-outcome": lambda **data: memory.evaluate(journal, **data),
        "suggestions": lambda subject, today: memory.suggestions(
            journal, subject, date.fromisoformat(today)
        ),
        "lesson-context": lambda subject, today, **data: memory.context(
            journal, subject, date.fromisoformat(today), **data
        ),
        "close-day": close_day,
        "saved-report": lambda day: retrospective.archived(journal, day),
        "weekly": lambda **options: retrospective.weekly(home, journal, **options),
        "friday": lambda day, closed, report: journal.friday(
            date.fromisoformat(day), closed, report
        ),
    }


def run(op, data, home):
    commands = actions(home)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    if op in commands:
        return commands[op](**data)
    journal = Journal(home / "journal.sqlite")
    try:
        return journal_actions(home, journal)[op](**data)
    finally:
        journal.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    home = Path.home() / ".learning-coach"
    # Obtain names without opening the user's database.
    choices = sorted(set(actions(home)) | set(journal_actions(home, Journal)))
    parser.add_argument("op", choices=choices)
    parser.add_argument("--home", type=Path, default=home)
    args = parser.parse_args()
    try:
        data = sys.stdin.read(8_000_001)
        if len(data) > 8_000_000:
            raise ValueError("input too large")
        result = run(args.op, json.loads(data), args.home.expanduser().resolve())
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        BridgeError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        print(
            json.dumps(
                {"error": str(exc), "code": getattr(exc, "code", "invalid_request")},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
