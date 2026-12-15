"""Explicitly selected, non-local course data only. No accounts, transcripts or scripts."""

import json
from dataclasses import replace

from . import assessment, evidence, memory
from .archive import safe
from .catalog import Catalog, Definition
from .store import Journal
from .workflow import Classroom

STATE = ".learning-coach-restored"


def select(home, names):
    if (
        not isinstance(names, list)
        or not all(isinstance(x, str) and x.strip() for x in names)
        or len(names) != len(set(names))
    ):
        raise ValueError("explicit course names required")
    catalog = Catalog(home)
    result = []
    for name in sorted(names):
        item = catalog.get(name)
        if item.course.strategy != "fullstack" or item.local_only:
            raise ValueError("course not eligible for private export")
        result.append(
            replace(item, route="", source="", hook=None, local_only=True).as_json()
        )
    return result


def capture(snapshot, names):
    home = snapshot.parent / "state"
    definitions = select(home, names)
    by_ref = {
        doc["event"]["reference"]: doc["event"] for doc in evidence.events(snapshot)
    }
    observations = []
    for path in sorted((home / "assessments").glob("*.json")):
        row = json.loads(safe(home.resolve(), "assessments/" + path.name).read_bytes())
        if row["course"] not in names or set(row["source"]) != {"reference"}:
            continue
        event = by_ref.get(row["source"]["reference"])
        if event is None or event.get("course") not in (None, row["course"]):
            raise ValueError("missing linked evidence")
        observations.append(
            {k: row[k] for k in ("course", "source", "dimensions", "created")}
        )
    return dict(
        definitions=definitions,
        observations=sorted(observations, key=lambda r: r["created"]),
    )


def rebuild(root, doc):
    if set(doc) != {"definitions", "observations"} or not doc["definitions"]:
        raise ValueError("invalid private course projection")
    home = root / STATE
    if home.exists() or home.is_symlink():
        raise ValueError("unexpected restore location")
    catalog = Catalog(home)
    selected = set()
    for data in doc["definitions"]:
        item = Definition.parse(data)
        if (
            data != item.as_json()
            or item.route
            or item.source
            or item.hook is not None
            or not item.local_only
            or item.course.strategy != "fullstack"
        ):
            raise ValueError("unsupported restored course")
        selected.add(item.course.name)
        catalog.register(
            definition=data, evidence="private recovery, verify settings before use"
        )
    journal = Journal(home / "journal.sqlite")
    try:
        room = Classroom(home, journal)
        for event in sorted(evidence.events(root), key=lambda d: d["created"]):
            subject = event["event"].get("course")
            if subject in selected:
                memory.capture_attempt(journal, subject, event)
        for row in doc["observations"]:
            if (
                set(row) != {"course", "source", "dimensions", "created"}
                or set(row["source"]) != {"reference"}
                or row["course"] not in selected
            ):
                raise ValueError("invalid assessment link")
            assessment.record(
                room, row["course"], row["source"], row["dimensions"], workspace=root
            )
        if journal.db.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise ValueError("private course restoration failed")
    finally:
        journal.db.close()
