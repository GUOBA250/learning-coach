"""Shared core for local planning and assessment, usable without classroom services."""

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from packages.bridge.bridge import BridgeError

from . import (
    activity,
    archive,
    bootstrap,
    domains,
    entry,
    evidence,
    extensions,
    install,
    operations,
    profiles,
    rules,
    subject,
)
from .catalog import Catalog, parse_course
from .planner import create, plan


def actions(home):
    catalog = Catalog(home)

    def named_action(course, data):
        definition = catalog.get(course)
        if not definition.hook:
            raise ValueError("no extension configured")
        return extensions.invoke(home, definition.hook, data)

    def preview_plan(courses, today, **options):
        return plan(
            [parse_course(c) for c in courses], date.fromisoformat(today), **options
        )

    def record_local(workspace, event, expected):
        if event["reference"].startswith(("LCROOM/", "LC-INDEPENDENT/")):
            raise ValueError("use the full runtime to verify the original source")
        return evidence.commit(workspace, event, expected)

    def record_course(**data):
        if data["reference"].startswith("LC-INDEPENDENT/"):
            raise ValueError("use the full runtime to verify the classroom")
        return subject.manual(home, **data)

    return {
        "course-record": record_course,
        "course-records": lambda **data: subject.history(home, **data),
        "course-due": lambda **data: subject.due(home, **data),
        "profile-list": lambda: profiles.list_profiles(home),
        "profile-preview": lambda source: profiles.preview(home, source),
        "profile-import": lambda **options: profiles.transfer(home, **options),
        "study": lambda **data: entry.select(home, **data),
        "introduce": evidence.introduce,
        "answer-preview": evidence.preview,
        "answer-record": record_local,
        "review-list": evidence.pending,
        "close-block": evidence.snapshot,
        "init": bootstrap.initialize,
        "audit": lambda workspace, today: bootstrap.audit(
            workspace, date.fromisoformat(today)
        ),
        "register": catalog.register,
        "catalog": lambda: [d.as_json() for d in catalog.list()],
        "course-history": catalog.history,
        "restore-course": catalog.restore_revision,
        "schedule": lambda **options: rules.plan(home, catalog.list(), **options),
        "propose-rule": lambda **options: rules.propose(home, **options),
        "decide-rule": lambda **options: rules.decide(home, **options),
        "rule-history": lambda name: rules.history(home, name),
        "rules": lambda day: rules.effective(home, day),
        "log-activity": lambda **options: activity.log(home, **options),
        "void-activity": lambda **options: activity.void(home, **options),
        "activity-summary": lambda **options: activity.period(home, **options),
        "register-hook": lambda **options: extensions.register(home, **options),
        "hook": named_action,
        "create": lambda request: asdict(create(request)),
        "plan": preview_plan,
        "gaps": domains.gaps,
        "assessment": domains.assess,
        "algorithm-review": lambda today, **options: domains.algorithm_review(
            date.fromisoformat(today), **options
        ),
        "change": lambda **options: operations.change(home, **options),
        "rollback": lambda name: install.activate(home, name),
        "snapshot": lambda source, target, today: archive.snapshot(
            Path(source), Path(target), date.fromisoformat(today)
        ),
        "restore": lambda source, target: archive.restore(Path(source), Path(target)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    home = Path.home() / ".learning-coach"
    parser.add_argument("op", choices=sorted(actions(home)))
    parser.add_argument("--home", type=Path, default=home)
    args = parser.parse_args()
    try:
        raw = sys.stdin.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ValueError("input too large")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        result = actions(args.home.expanduser().resolve())[args.op](**data)
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        BridgeError,
        subprocess.SubprocessError,
    ) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
