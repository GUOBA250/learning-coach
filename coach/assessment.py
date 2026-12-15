"""Evidence-linked dimension observations. The subject ledger remains authoritative."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

from packages.bridge.bridge import load_checker, locate_rows, write_object

from . import domains, entry, evidence, practice
from .archive import digest, safe
from .catalog import Catalog
from .common import lock

OUTCOMES = {"met": "达到", "gap": "有缺口", "partial": "部分达到"}


def _dimensions(home, course):
    profile = Catalog(home).get(course)
    return profile, domains.policy(
        profile.course.strategy, profile.overrides
    ).dimensions


def _attempt(workspace, reference, cache):
    if "answers" not in cache:
        docs, _ = evidence.checked_history(workspace)
        cache["answers"] = {d["event"]["reference"]: d for d in docs}
    if reference not in cache["answers"]:
        raise ValueError("no committed answer")
    return cache["answers"][reference]


def _source(room, profile, source, workspace, cache=None):
    if set(source) == {"course_reference", "item"}:
        from .subject import history

        if source["course_reference"].startswith("LC2/"):
            raise ValueError("verify imported lessons against the source segment")
        name = profile.course.name
        records = history(room.home.parent, name)
        doc = next(
            (r for r in records if r["reference"] == source["course_reference"]), None
        )
        item = (
            next((i for i in doc["items"] if i["id"] == source["item"]), None)
            if doc
            else None
        )
        if not item or not item["answer"].strip():
            raise ValueError("no course answer")
        return dict(
            day=doc["day"],
            topic=item["id"],
            phase=item["phase"],
            source=source,
            marker="LC-COURSE/" + digest(json.dumps(doc, sort_keys=True).encode()),
            ledger=None,
        ), item
    if set(source) == {"reference"}:
        if profile.course.strategy != "fullstack" or not workspace:
            raise ValueError("source does not belong to this course")
        doc = _attempt(workspace, source["reference"], {} if cache is None else cache)
        e = doc["event"]
        if not e.get("course"):
            candidates = [
                c.course.name
                for c in Catalog(room.home.parent).list()
                if c.course.strategy == "fullstack"
            ]
            if candidates != [profile.course.name]:
                raise ValueError("ambiguous course for legacy answer")
        elif e["course"] != profile.course.name:
            raise ValueError("attempt belongs to another course")
        phase = e["phase"]
        if (
            e["ledger"] == "算法台账.md"
            and phase == "independent"
            and (not e["closed_book"] or e["first"])
        ):
            phase = "practice"
        return dict(
            day=e["day"],
            topic=e["id"],
            phase=phase,
            source=source,
            marker=doc["marker"],
            ledger=e["ledger"],
        ), e
    if set(source) != {"segment_id", "item"}:
        raise ValueError("expected an answer or an imported lesson item")
    state = room.read(source["segment_id"])
    task = state["task"]
    if (
        state["status"] != "imported"
        or task["mode"] == "independent"
        or task["subject"] != profile.course.name
        or task["strategy"] != profile.course.strategy
    ):
        raise ValueError("unverified lesson")
    item = next(
        (x for x in state["receipt"]["items"] if x["id"] == source["item"]), None
    )
    if not item or item["outcome"] == "not_started" or not item["answer"].strip():
        raise ValueError("no actual student answer")
    real = state["receipt"].get("sources", {}).get(item["id"], source["segment_id"])
    original = room.read(real)
    if (
        original["task"]["task_id"] != task["task_id"]
        or item not in original["receipt"]["items"]
    ):
        raise ValueError("missing original lesson segment")
    from .native import evidence as native_evidence

    if not any(
        t["source"] == "student" and t["answer"] == item["answer"]
        for t in native_evidence(room, real)["turns"]
    ):
        raise ValueError("no matching student turn")
    return dict(
        day=state["study_day"],
        topic=item["id"],
        phase="assisted",
        source=source,
        marker="LC2/" + real + "/" + item["id"],
        ledger=state.get("ledger"),
    ), item


def record(room, course, source, dimensions, workspace=None):
    home = room.home.parent
    profile, rubric = _dimensions(home, course)
    base, answer = _source(room, profile, source, workspace)
    if (
        not dimensions
        or not isinstance(dimensions, dict)
        or not set(dimensions) <= set(rubric)
    ):
        raise ValueError("choose only the observed course dimensions")
    for key, pair in dimensions.items():
        if (
            not isinstance(pair, dict)
            or set(pair) != {"outcome", "reason"}
            or pair["outcome"] not in OUTCOMES
            or not isinstance(pair["reason"], str)
            or not pair["reason"].strip()
        ):
            raise ValueError("each dimension requires a judgement and evidence")
        if (
            key == "实现"
            and pair["outcome"] == "met"
            and not (
                answer.get("tested") is True
                and answer.get("full_code") is True
                and answer.get("test_evidence", "").strip()
                and answer.get("correct", True) is True
                and (answer.get("correct") is True or answer.get("score") == 2)
            )
        ):
            raise ValueError("implementation requires actual tested code")
        if (
            key == "保持"
            and pair["outcome"] == "met"
            and base["phase"] != "independent"
        ):
            raise ValueError("retention requires later independent evidence")
    key = digest(json.dumps([course, base["marker"]]).encode())
    result = dict(**base, course=course, dimensions=dimensions, version=1)
    with lock(home / "assessments"):
        file = safe(home.resolve(), "assessments/" + key + ".json")
        if file.exists():
            existing = json.loads(file.read_bytes())
            if any(existing[k] != value for k, value in result.items()):
                raise ValueError("observation already exists, retain original evidence")
            return existing
        result["created"] = datetime.now(timezone.utc).isoformat()
        write_object(file, result)
        return result


def summary(room, course, day, workspace=None, topic=None, ledger=None):
    home = room.home.parent
    profile, rubric = _dimensions(home, course)
    today = date.fromisoformat(day)
    observations = []
    cache = {}
    for path in (home / "assessments").glob("*.json"):
        row = json.loads(safe(home.resolve(), "assessments/" + path.name).read_bytes())
        if (
            row["course"] != course
            or date.fromisoformat(row["day"]) > today
            or topic
            and row["topic"] != topic
            or ledger
            and row["ledger"] != ledger
        ):
            continue
        verified, _ = _source(room, profile, row["source"], workspace, cache)
        if any(row[key] != value for key, value in verified.items()):
            raise ValueError("assessment source changed")
        observations.append(row)
    axes = {key: {"independent": "待测", "practice": "待测"} for key in rubric}
    for row in sorted(observations, key=lambda r: (r["day"], r["created"])):
        for key, detail in row["dimensions"].items():
            if key in axes:
                lane = "independent" if row["phase"] == "independent" else "practice"
                axes[key][lane] = dict(
                    result=OUTCOMES[detail["outcome"]],
                    reason=detail["reason"],
                    day=row["day"],
                    source=row["source"],
                    topic=row["topic"],
                )
    return dict(course=course, day=day, dimensions=axes, observations=len(observations))


def _room_event(
    home,
    root,
    ident,
    course,
    workspace,
    ledger,
    item,
    day,
    phase,
    judgement,
    score,
    gap="",
    declaration="",
    test_evidence="",
    full_code=False,
):
    """Turn a read-back submission into a reviewed preview, never a self-graded pass."""
    catalog = Catalog(home)
    if (
        catalog.get(course).course.strategy != "fullstack"
        or ledger != load_checker().FILES[0]
    ):
        raise ValueError("use the engineering question ledger")
    if not practice.SHA.fullmatch(ident) or phase not in {
        "independent",
        "first_practice",
        "assisted",
    }:
        raise ValueError("invalid assessment phase")
    ack = json.loads(safe(home.resolve(), "practice/" + ident + ".json").read_bytes())
    current = ack["request"]
    if (
        current["kind"] != "submit"
        or current["status"] == "legacy"
        or not ack["history"]
        or ack["history"][0]["status"] != "delivered"
        or not ack["history"][0]["evidence"].strip()
    ):
        raise ValueError("read back a current submission first")
    root = practice._root(root)
    with lock(root):
        verified = practice._entry(root, safe(root, current["source"]))
    if (
        any(current[k] != v for k, v in verified.items() if k != "modified")
        or verified["id"] != ident
    ):
        raise ValueError("submission identity changed")
    if phase == "independent" and (
        current["mode"] != "independent"
        or current["helped_before"]
        or current["changed_since_first"]
        or not declaration.strip()
    ):
        raise ValueError("keep assisted or revised answers separate")
    if type(full_code) is not bool or type(score) is not int or score not in (0, 1, 2):
        raise ValueError("record actual implementation and score")
    if score == 2 and not (test_evidence.strip() and full_code):
        raise ValueError("self tests do not establish a verified pass")
    task = next(t for t in practice.catalog() if t["id"] == current["exercise"])
    row = locate_rows(Path(workspace).resolve(), load_checker(), ledger, [item])[item]
    if not entry.match_exercise(row, task):
        raise ValueError("match the exercise to its implementation record first")
    event = dict(
        course=course,
        ledger=ledger,
        id=item,
        day=day,
        phase=phase,
        question=task["title"] + " · " + task["signature"],
        reference="LCROOM/" + ident,
        source="练习室 "
        + current["exercise"]
        + "/"
        + current["attempt"]
        + " @"
        + current["revision"],
        answer=current["code"],
        gap=gap,
        score=score,
        judgement=judgement,
        declaration=declaration,
        implementation=True,
        full_code=full_code,
        tested=bool(test_evidence.strip()),
        test_evidence=test_evidence,
    )
    return event


def room_attempt(home, root, workspace, **data):
    return evidence.preview(
        workspace, _room_event(home, root, workspace=workspace, **data)
    )


def verify_room_event(home, root, workspace, event):
    ident = event["reference"].removeprefix("LCROOM/")
    options = {
        k: event[k]
        for k in (
            "course",
            "ledger",
            "day",
            "phase",
            "judgement",
            "score",
            "gap",
            "declaration",
            "test_evidence",
            "full_code",
        )
    }
    verified = _room_event(
        home, root, ident, workspace=workspace, item=event["id"], **options
    )
    if verified != event:
        raise ValueError("assessment does not match the verified submission")
