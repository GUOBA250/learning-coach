"""Local time accounting. Recorded work is separate from grades and model latency."""

import json
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from packages.bridge.bridge import write_object

from .archive import digest, safe
from .catalog import Catalog
from .common import lock


def local_time(value, zone):
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(zone) if parsed.tzinfo else parsed.replace(tzinfo=zone)


def _path(home, reference):
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError("time record requires a reference")
    return safe(home.resolve(), "activity/" + digest(reference.encode()) + ".json")


def events(home):
    result = []
    for file in (home / "activity").glob("*.json"):
        row = json.loads(safe(home.resolve(), "activity/" + file.name).read_bytes())
        if row["version"] != 1 or _path(home, row["reference"]) != file.resolve():
            raise ValueError("invalid time record")
        if not row.get("void"):
            result.append(row)
    return sorted(result, key=lambda r: r["started"])


def log(
    home,
    course,
    unit,
    reference,
    started,
    ended,
    complete,
    evidence,
    excluded=None,
    planned=None,
    zone="Asia/Shanghai",
):
    definition = Catalog(home).get(course)
    allowed = {course, *[u["label"] for u in definition.units]}
    if (
        unit not in allowed
        or type(complete) is not bool
        or not isinstance(evidence, str)
        or not evidence.strip()
    ):
        raise ValueError("unverified study unit")
    loc = ZoneInfo(zone)
    first, last = local_time(started, loc), local_time(ended, loc)
    if (
        first.date() != last.date()
        or last <= first
        or first.second
        or last.second
        or first.microsecond
        or last.microsecond
    ):
        raise ValueError("record a single day at minute precision")
    if excluded is None:
        excluded = {}
    if (
        not isinstance(excluded, dict)
        or not set(excluded) <= {"rest", "waiting", "maintenance", "other"}
        or any(type(v) is not int or v < 0 for v in excluded.values())
    ):
        raise ValueError("invalid non-study minutes")
    actual = int((last.timestamp() - first.timestamp()) // 60) - sum(excluded.values())
    if (
        actual < 0
        or (actual == 0 and complete)
        or (
            planned is not None
            and (type(planned) is not int or not 1 <= planned <= 1440)
        )
    ):
        raise ValueError("inconsistent active time")
    record = dict(
        version=1,
        course=course,
        unit=unit,
        reference=reference,
        started=first.astimezone(timezone.utc).isoformat(),
        ended=last.astimezone(timezone.utc).isoformat(),
        minutes=actual,
        complete=complete,
        evidence=evidence,
        excluded=excluded,
        planned=planned,
        zone=zone,
    )
    path = _path(home, reference)
    with lock(home / "activity"):
        if path.exists():
            if json.loads(path.read_bytes()) != record:
                raise ValueError("conflicting time record")
            return record
        for row in events(home):
            if record["started"] < row["ended"] and row["started"] < record["ended"]:
                raise ValueError("time already accounted for")
        write_object(path, record)
        return record


def void(home, reference, reason):
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason required")
    path = _path(home, reference)
    with lock(home / "activity"):
        record = json.loads(path.read_bytes())
        if "void" in record:
            if record["void"]["reason"] != reason:
                raise ValueError("record already withdrawn")
            return False
        record["void"] = dict(reason=reason, at=datetime.now(timezone.utc).isoformat())
        write_object(path, record)
        return True


def period(home, first, last, zone="Asia/Shanghai"):
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    if end < start:
        raise ValueError("invalid study period")
    loc = ZoneInfo(zone)
    records = [
        item
        for item in events(home)
        if start <= local_time(item["started"], loc).date() <= end
    ]
    courses, omitted = Counter(), Counter()
    for row in records:
        courses[row["course"]] += row["minutes"]
        omitted.update(row["excluded"])
    return dict(
        minutes=sum(courses.values()),
        courses=dict(courses),
        excluded=dict(omitted),
        records=len(records),
    )


def pace(records, today, zone):
    """Use only recent complete blocks with explicit budgets, and bound their influence."""
    samples = {}
    for record in records:
        day = local_time(record["ended"], zone).date()
        if (
            today - timedelta(days=30) <= day < today
            and record["complete"]
            and record["planned"]
        ):
            samples.setdefault(record["course"], []).append(
                record["minutes"] / record["planned"]
            )
    return {
        name: max(0.75, min(1.25, median(values[-5:])))
        for name, values in samples.items()
        if len(values) >= 2
    }
