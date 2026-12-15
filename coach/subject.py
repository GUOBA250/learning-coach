"""Shared course records for general study. Dedicated subject ledgers stay authoritative."""

import json
from datetime import date, datetime, timezone

from packages.bridge.bridge import write_object

from .archive import digest, safe
from .catalog import Catalog
from .common import lock

PHASES = {"practice", "assisted", "independent", "taught", "unresolved"}
ITEM = {
    "id",
    "question",
    "answer",
    "gap",
    "hints",
    "phase",
    "next_step",
    "declaration",
    "judgement",
    "outcome",
    "due",
}


def _hash(data):
    return digest(
        json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True).encode()
    )


def _file(home, course, reference):
    return safe(
        home.resolve(), "course-records/" + _hash([course, reference]) + ".json"
    )


def history(home, course, day=None):
    entry = Catalog(home).get(course)
    if entry.course.strategy == "fullstack":
        raise ValueError("use the fullstack ledgers")
    if day is not None:
        day = date.fromisoformat(day)
    records = []
    for f in (home / "course-records").glob("*.json"):
        row = json.loads(safe(home.resolve(), "course-records/" + f.name).read_bytes())
        doc = row["record"]
        if (
            row["version"] != 1
            or row["digest"] != _hash(doc)
            or f.resolve() != _file(home, doc["course"], doc["reference"])
        ):
            raise ValueError("course evidence changed")
        if doc["course"] == course and (
            not day or date.fromisoformat(doc["day"]) <= day
        ):
            records.append(doc)
    return sorted(records, key=lambda d: (d["day"], d["created"]))


def _check(item, day, prior):
    if (
        set(item) != ITEM
        or item["phase"] not in PHASES
        or not isinstance(item["hints"], list)
        or not all(isinstance(item[k], str) for k in ITEM - {"due", "hints"})
        or any(not item[k].strip() for k in ("id", "question"))
        or not all(isinstance(h, str) and h.strip() for h in item["hints"])
    ):
        raise ValueError("invalid course observation")
    if item["due"] is not None and date.fromisoformat(item["due"]) <= day:
        raise ValueError("choose a later review date")
    if item["phase"] not in ("taught", "unresolved") and not item["answer"].strip():
        raise ValueError("missing original answer")
    if item["phase"] == "independent":
        if (
            item["hints"]
            or not item["declaration"].strip()
            or not item["judgement"].strip()
        ):
            raise ValueError("independent evidence and verification required")
        if (
            item["outcome"] not in {"met", "gap", "partial"}
            or item["outcome"] != "met"
            and not item["gap"].strip()
        ):
            raise ValueError("missing observation")
        if (
            not prior
            or prior[-1][0] >= day
            or not any(i["phase"] != "unresolved" for _, i in prior)
        ):
            raise ValueError("need earlier study and an independent day")
    elif item["outcome"] != "ungraded":
        raise ValueError("practice does not establish an independent grade")
    if item["outcome"] != "met" and (
        not item["next_step"].strip() or item["due"] is None
    ):
        raise ValueError("identify what to revisit and when")


def _append(home, course, day, reference, source, items):
    when = date.fromisoformat(day)
    profile = Catalog(home).get(course)
    if (
        profile.course.strategy == "fullstack"
        or profile.course.done
        or not items
        or not all(isinstance(s, str) and s.strip() for s in (reference, source))
    ):
        raise ValueError("expected an active general course and evidence")
    if len({i["id"] for i in items}) != len(items):
        raise ValueError("one observation per topic and event")
    record = dict(
        course=course, day=day, reference=reference, source=source, items=items
    )
    with lock(home / "course-records"):
        path = _file(home, course, reference)
        previous = history(home, course)
        if path.exists():
            prior = next(r for r in previous if r["reference"] == reference)
            if any(prior[k] != v for k, v in record.items()):
                raise ValueError("original course record cannot be changed")
            return prior
        for item in items:
            prior = [
                (date.fromisoformat(r["day"]), i)
                for r in previous
                for i in r["items"]
                if i["id"] == item["id"]
            ]
            if prior and prior[-1][0] > when:
                raise ValueError("newer evidence already exists")
            _check(item, when, prior)
        record["created"] = datetime.now(timezone.utc).isoformat()
        write_object(path, dict(version=1, record=record, digest=_hash(record)))
        return record


def manual(
    home,
    course,
    day,
    reference,
    source,
    topic,
    question,
    phase,
    answer="",
    gap="",
    hints=None,
    next_step="",
    due=None,
    outcome="ungraded",
    declaration="",
    judgement="",
):
    if reference.startswith("LC2/"):
        raise ValueError("use verified classroom import")
    item = dict(
        id=topic,
        question=question,
        phase=phase,
        answer=answer,
        gap=gap,
        hints=[] if hints is None else hints,
        next_step=next_step,
        due=due,
        outcome=outcome,
        declaration=declaration,
        judgement=judgement,
    )
    return _append(home, course, day, reference, source, [item])


def scheduled(records, day):
    by_topic = {}
    for doc in records:
        for item in doc["items"]:
            if item["outcome"] == "met" and not item["due"]:
                by_topic.pop(item["id"], None)
                continue
            by_topic[item["id"]] = dict(
                id=item["id"],
                question=item["question"],
                due=item["due"],
                last=doc["day"],
                reference=doc["reference"],
            )
    return sorted(
        [
            r
            for r in by_topic.values()
            if r["due"] and date.fromisoformat(r["due"]) <= date.fromisoformat(day)
        ],
        key=lambda r: (r["due"], r["last"], r["id"]),
    )


def due(home, course, day):
    return scheduled(history(home, course, day), day)


def import_general(room, state, day, due):
    """Called with the lesson lock. An imported teaching receipt can never confer a grade."""
    from .continuity import cached
    from .memory import capture_lesson

    task = state["task"]
    if date.fromisoformat(due) <= date.fromisoformat(day):
        raise ValueError("choose a later review date")
    course = task["subject"]
    home = room.home.parent
    entry = Catalog(home).get(course)
    if (
        "local_record" in state
        or "ledger" in state
        or task["strategy"] != entry.course.strategy
        or task["strategy"] == "fullstack"
        or task["mode"] == "independent"
        or state["status"] not in {"finish", "imported"}
    ):
        raise ValueError(
            "use the designated course adapter or independent verification"
        )
    if state["status"] == "imported":
        if state.get("study_day") != day or state.get("due") != due:
            raise ValueError("previous import dates differ")
        capture_lesson(room.journal, state)
        return state["reviews"]
    verified = room.reconcile(state, {"turns": cached(room.journal, state)})
    if verified != state["receipt"]:
        raise ValueError("receipt no longer matches the source")
    observed = []
    for spec, item in zip(task["items"], verified["items"], strict=True):
        if item["outcome"] == "not_started":
            continue
        phase = {
            "explained": "taught",
            "unresolved": "unresolved",
            "assisted_pass": "assisted",
            "answered": "practice",
        }[item["outcome"]]
        observed.append(
            dict(
                id=item["id"],
                question=spec["question"],
                phase=phase,
                answer=item["answer"],
                hints=item["hints"],
                gap=item["gap"],
                next_step=item["next_step"],
                declaration="",
                judgement="",
                due=due,
                outcome="ungraded",
            )
        )
    if observed:
        _append(
            home, course, day, "LC2/" + task["task_id"], task["segment_id"], observed
        )
    state.update(
        status="imported",
        study_day=day,
        due=due,
        imported_at=datetime.now(timezone.utc).isoformat(),
        reviews={i["id"]: i["due"] for i in observed},
    )
    room.save(state)
    capture_lesson(room.journal, state)
    return state["reviews"]
