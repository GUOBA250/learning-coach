"""Typed scheduling rules. Observations cannot execute or change an approved decision."""

import json
import re
import unicodedata
from datetime import date, datetime, time, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from packages.bridge.bridge import uuid_text, write_object

from . import activity
from .archive import safe
from .common import lock
from .schedule import schedule

NAMES = {
    "weekdays": (
        "calendar.days",
        "study days",
        "weekend",
        "weekend rest",
        "学习日",
        "学习星期",
        "周末",
        "周末休息",
        "周末全休",
        "周末安排",
        "双休",
        "双休日",
        "双休日休息",
    ),
    "stop": (
        "calendar.stop",
        "cutoff",
        "hard stop",
        "截止时间",
        "学习截止时间",
        "每日截止",
        "最晚学习时间",
        "学习截止",
    ),
    "daily_minutes": (
        "calendar.minutes",
        "每日时长",
        "日预算",
        "每日学习时间",
        "日常学习时长",
        "每日预算",
    ),
    "return_unit": ("calendar.return", "回归日安排", "回归日第一块", "回归日首项"),
    "break_minutes": ("calendar.break", "课间休息", "课间分钟"),
    "timezone": ("calendar.timezone", "时区"),
}
OTHER = {
    "teaching.provider": (
        "讲师",
        "教学分工",
        "教学提供方",
        "讲解分工",
        "讲解模型",
        "教师",
    ),
    "teaching.warmup": ("热身", "默认热身", "开场热身", "warmup"),
    "interaction.popups": ("弹窗", "交互选择", "弹窗确认", "popups"),
    "assessment.independence": ("闭卷", "独立复测", "独立验收", "闭卷规则"),
}


def _normalize(name):
    if not isinstance(name, str):
        raise ValueError("rule name must be text")
    result = unicodedata.normalize("NFKC", name).casefold()
    return "".join(c for c in result if c.isalnum())


ALIASES = {
    _normalize(alias): key
    for key, names in {**NAMES, **OTHER}.items()
    for alias in (key, *names)
}


def concept(name):
    value = _normalize(name)
    if not value:
        raise ValueError("empty rule name")
    return ALIASES.get(value, unicodedata.normalize("NFKC", name).strip().casefold())


def value_for(key, value):
    if key not in NAMES:
        raise ValueError("unknown executable rule")
    if key == "weekdays":
        if (
            not isinstance(value, list)
            or any(type(d) is not int or d not in range(7) for d in value)
            or len(value) != len(set(value))
        ):
            raise ValueError("expected unique weekdays")
        value = sorted(value)
    elif key == "stop":
        if not isinstance(value, str) or not re.fullmatch(r"\d\d:\d\d", value):
            raise ValueError("expected a local HH:MM cutoff")
        time.fromisoformat(value)
    elif key in ("daily_minutes", "break_minutes"):
        if type(value) is not int or not 0 <= value <= 1440:
            raise ValueError("invalid minutes")
    elif key == "timezone":
        ZoneInfo(value)
    elif not isinstance(value, str) or not value.strip():
        raise ValueError("unit required")
    return value


def _path(home, key):
    if key not in NAMES:
        raise ValueError("unknown rule")
    return safe(home.resolve(), "rules/" + key + ".json")


def history(home, name):
    key = concept(name)
    path = _path(home, key)
    if not path.exists():
        return []
    doc = json.loads(path.read_bytes())
    if doc["version"] != 1 or doc["key"] != key:
        raise ValueError("unrecognized policy history")
    for entry in doc["entries"]:
        if (
            entry["key"] != key
            or entry["status"] not in ("proposed", "rejected", "approved")
            or (entry["status"] != "proposed" and not entry.get("decision"))
        ):
            raise ValueError("invalid policy decision")
        value_for(key, entry["value"])
    return doc["entries"]


def _save(home, key, entries):
    write_object(_path(home, key), dict(version=1, key=key, entries=entries))


def propose(home, name, value, reason, day, expires=None):
    key = concept(name)
    value = value_for(key, value)
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("missing source")
    start = date.fromisoformat(day)
    if expires and date.fromisoformat(expires) < start:
        raise ValueError("expiry before start")
    with lock(home / "rules"):
        entries = history(home, name)
        approved = [e for e in entries if e["status"] == "approved"]
        if approved and approved[-1]["day"] > day:
            raise ValueError("cannot replace a newer decision")
        pending = dict(
            key=key,
            value=value,
            reason=reason,
            day=day,
            expires=expires,
            revision=len(approved),
            status="proposed",
        )
        for entry in entries:
            if all(entry.get(k) == v for k, v in pending.items()):
                return entry
        pending.update(id=str(uuid4()), created=datetime.now(timezone.utc).isoformat())
        entries.append(pending)
        _save(home, key, entries)
        return pending


def decide(home, name, proposal, accepted, decision):
    key = concept(name)
    if (
        type(accepted) is not bool
        or not isinstance(decision, str)
        or not decision.strip()
    ):
        raise ValueError("a confirmed user response is required")
    with lock(home / "rules"):
        entries = history(home, name)
        selected = next((e for e in entries if e["id"] == uuid_text(proposal)), None)
        status = "approved" if accepted else "rejected"
        if not selected:
            raise ValueError("no such proposal")
        if selected["status"] == status and selected["decision"] == decision:
            return selected
        if selected["status"] != "proposed" or (
            accepted
            and selected["revision"] != sum(e["status"] == "approved" for e in entries)
        ):
            raise ValueError("proposal changed or was already decided")
        selected.update(
            status=status,
            decision=decision,
            decided_at=datetime.now(timezone.utc).isoformat(),
        )
        _save(home, key, entries)
        return selected


def effective(home, day):
    date.fromisoformat(day)
    result = {}
    for key in NAMES:
        approved = [
            e
            for e in history(home, key)
            if e["status"] == "approved"
            and e["day"] <= day
            and (not e["expires"] or e["expires"] >= day)
        ]
        if approved:
            result[key] = approved[-1]["value"]
    return result


def plan(home, entries, **options):
    if "records" in options:
        raise ValueError("use locally verified activity records")
    records = activity.events(home)
    when = datetime.fromisoformat(options["start"])
    initial = when.astimezone(ZoneInfo("Asia/Shanghai")) if when.tzinfo else when
    rules = effective(home, initial.date().isoformat())
    override = options.get("override")
    zone = ZoneInfo(
        options.get("timezone", "Asia/Shanghai")
        if override
        else rules.get("timezone", options.get("timezone", "Asia/Shanghai"))
    )
    local = activity.local_time(options["start"], zone)
    rules = effective(home, local.date().isoformat())
    changes = []
    for key, value in rules.items():
        if key == "daily_minutes":
            actual = sum(
                row["minutes"]
                for row in records
                if activity.local_time(row["started"], zone).date() == local.date()
            )
            if not override:
                available = max(0, value - actual)
                if options["minutes"] > available:
                    options["minutes"] = available
                    changes.append(f"按本人日预算还可安排 {available} 分钟")
            continue
        if options.get(key) != value and key in options and not override:
            changes.append("保留本人已确认的 " + key + " 规则")
        if not override or key not in options:
            options[key] = value
    result = schedule(entries, records=records, **options)
    if changes and result["changes"] != ["休息"]:
        result["changes"].extend(changes)
    return result
