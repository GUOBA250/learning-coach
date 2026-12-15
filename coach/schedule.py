"""Allocate only uncompleted work into actual free windows, with transparent adjustments."""

from collections import Counter
from dataclasses import replace
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .activity import local_time, pace
from .planner import rank


def _shares(entries, minutes, today, speeds):
    budgets = {d.course.name: d.course.minutes for d in entries}
    if sum(budgets.values()) <= minutes:
        return budgets
    allocated = dict.fromkeys(budgets, 0)
    weights = {
        d.course.name: rank(d.course, today)[1]
        * d.course.minutes
        * speeds.get(d.course.name, 1)
        for d in entries
    }
    for _ in range(minutes):
        eligible = (k for k in budgets if allocated[k] < budgets[k])
        name = max(eligible, key=lambda k: weights[k] / (allocated[k] + 1))
        allocated[name] += 1
    return allocated


def allocate(entries, today, minutes, direct=None, *, speeds=None, urgent_active=None):
    speeds = speeds or {}
    active = [
        d for d in entries if not d.course.done and (not d.start or d.start <= today)
    ]
    if direct:
        active = [d for d in active if d.course.name == direct]
        if len(active) != 1:
            raise ValueError("requested course is unavailable")
    if len({d.course.name for d in active}) != len(active):
        raise ValueError("duplicate course")
    ordered = sorted(active, key=lambda d: rank(d.course, today), reverse=True)
    urgent = [d for d in ordered if rank(d.course, today)[0]]
    regular = [d for d in ordered if not rank(d.course, today)[0]]
    maintain = bool(urgent if urgent_active is None else urgent_active) and not direct
    allocations = []
    for temporary, tier in ((True, urgent), (False, regular)):
        if not tier or minutes <= 0:
            continue
        if not temporary and maintain:
            tier = [
                replace(
                    d,
                    course=replace(
                        d.course, minutes=min(d.course.minutes, d.review_limit)
                    ),
                    units=(),
                    channels={
                        k: v for k, v in d.channels.items() if k == d.course.name
                    },
                )
                if d.review_limit is not None
                else d
                for d in tier
                if d.review_limit != 0
            ]
        counts = _shares(tier, minutes, today, speeds)
        for d in tier:
            course = d.course
            take = counts[course.name]
            if not take:
                continue
            reason = (
                "指定直达"
                if direct
                else "限期优先"
                if temporary
                else "复习维持"
                if maintain
                else "长期目标"
            )
            if course.deadline:
                reason += f"，{'暂估' if d.tentative else '截止'} {course.deadline.isoformat()}"
                if today > course.deadline:
                    reason += " 已过，核对最新安排"
            if course.gap is not None:
                reason += f"，目标差距 {course.gap:.0%}"
            if course.value != 1:
                reason += f"，长期权重 {course.value:g}"
            if course.name in speeds and speeds[course.name] != 1:
                reason += f"，近期净用时系数 {speeds[course.name]:.2f}"
            allocations.append((d, take, reason))
            minutes -= take
    return allocations


def _windows(begin, end, busy):
    ranges = []
    for entry in busy:
        if set(entry) != {"start", "end"}:
            raise ValueError("busy time needs start and end")
        a, b = (time.fromisoformat(entry[k]) for k in ("start", "end"))
        if (
            a.tzinfo
            or b.tzinfo
            or a >= b
            or a.second
            or b.second
            or a.microsecond
            or b.microsecond
        ):
            raise ValueError("use local HH:MM time ranges")
        start, stop = (
            datetime.combine(begin.date(), value, begin.tzinfo) for value in (a, b)
        )
        if start < end and stop > begin:
            ranges.append((max(begin, start), min(end, stop)))
    result = []
    cursor = begin
    for a, b in sorted(ranges):
        if a > cursor:
            result.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < end:
        result.append((cursor, end))
    return result


def _remaining(entry, records):
    name = entry.course.name
    rows = [r for r in records if r["course"] == name]
    if not rows:
        return entry
    used = Counter()
    completed = set()
    for row in rows:
        used[row["unit"]] += row["minutes"]
        if row["complete"]:
            completed.add(row["unit"])
    left = max(0, entry.course.minutes - sum(used.values()))
    if name in completed or not left:
        return None
    units = []
    if entry.units:
        for item in entry.units:
            key = item["label"]
            if key in completed:
                continue
            spent = min(item["minutes"], used[key])
            used[key] -= spent
            minutes = min(item["minutes"] - spent, left)
            if minutes:
                units.append(dict(label=key, minutes=minutes))
                left -= minutes
        left = sum(u["minutes"] for u in units)
        if not left:
            return None
    limit = entry.review_limit
    if limit is not None:
        limit = max(0, limit - sum(r["minutes"] for r in rows))
    return replace(
        entry,
        course=replace(entry.course, minutes=left),
        units=tuple(units),
        channels={
            k: v
            for k, v in entry.channels.items()
            if k in {name, *(u["label"] for u in units)}
        },
        review_limit=limit,
    )


def schedule(
    entries,
    *,
    start,
    minutes,
    energy=1.0,
    direct=None,
    rest=False,
    timezone="Asia/Shanghai",
    weekdays=(0, 1, 2, 3, 4),
    stop="20:00",
    break_minutes=0,
    override=None,
    return_day=None,
    return_unit=None,
    busy=(),
    records=(),
    _owners=None,
):
    if (
        type(minutes) is not int
        or not 0 <= minutes <= 1440
        or type(energy) not in (float, int)
        or not 0 <= energy <= 1
        or type(break_minutes) is not int
        or break_minutes < 0
        or break_minutes > 1440
        or type(rest) is not bool
        or return_day is not None
        and type(return_day) is not bool
        or any(type(d) is not int or d not in range(7) for d in weekdays)
    ):
        raise ValueError("invalid time budget")
    zone = ZoneInfo(timezone)
    begin = local_time(start, zone)
    if begin.second or begin.microsecond:
        begin = begin.replace(second=0, microsecond=0) + timedelta(minutes=1)
    today = begin.date()
    if override is not None and (not isinstance(override, str) or not override.strip()):
        raise ValueError("override needs an explicit request")
    if rest or energy == 0 or (today.weekday() not in weekdays and not override):
        return {"day": today.isoformat(), "blocks": [], "changes": ["休息"], "total": 0}
    stop_time = time.fromisoformat(stop)
    if stop_time.tzinfo or stop_time.second or stop_time.microsecond:
        raise ValueError("expected a local minute cutoff")
    end = datetime.combine(today, stop_time, zone)
    if override:
        end = min(
            begin + timedelta(minutes=minutes),
            datetime.combine(today + timedelta(days=1), time(), zone),
        )
    today_rows = [r for r in records if local_time(r["started"], zone).date() == today]
    previous = [
        local_time(r["ended"], zone).date()
        for r in records
        if r["minutes"] > 0 and local_time(r["ended"], zone).date() < today
    ]
    if return_day is None:
        return_day = today.weekday() == 0 or bool(
            previous and (today - max(previous)).days >= 2
        )
    changes = []
    if today_rows:
        count = sum(r["minutes"] for r in today_rows)
        if count:
            changes.append(f"已记录净学习 {count} 分钟，按剩余任务安排")
        begin = max(begin, max(local_time(r["ended"], zone) for r in today_rows))
    windows = _windows(begin, end, busy)
    free = sum(int((b - a).total_seconds() // 60) for a, b in windows)
    budget = min(int(minutes * energy), free)
    if busy and free < max(0, int((end - begin).total_seconds() // 60)):
        changes.append("避开已占用时段")
    if budget < minutes:
        changes.append(f"可用时间调整为 {budget} 分钟")
    active = [
        d for d in entries if not d.course.done and (not d.start or d.start <= today)
    ]
    if direct and len([d for d in active if d.course.name == direct]) != 1:
        raise ValueError("requested course is unavailable")
    urgent = any(rank(d.course, today)[0] for d in active)
    remaining = []
    for definition in active:
        if direct and direct != definition.course.name:
            continue
        adjusted = _remaining(definition, today_rows)
        if adjusted:
            remaining.append(adjusted)
        else:
            changes.append(
                dict(
                    course=definition.course.name,
                    minutes=0,
                    reason="今日计划已完成或预算已用完",
                )
            )
    partitions = (
        allocate(
            remaining,
            today,
            budget,
            direct,
            speeds=pace(records, today, zone),
            urgent_active=urgent,
        )
        if remaining
        else []
    )
    cursor = begin
    i = 0
    blocks = []
    for definition, take, reason in partitions:
        course = definition.course
        units = list(definition.units) or [dict(label=course.name, minutes=take)]
        if (
            return_day
            and return_unit
            and course.strategy == "fullstack"
            and definition.units
        ):
            index = next(
                (j for j, u in enumerate(units) if u["label"] == return_unit), None
            )
            if index is not None:
                priority = units.pop(index)
                used = sum(
                    r["minutes"]
                    for r in today_rows
                    if r["unit"] == return_unit and r["course"] == course.name
                )
                first = min(priority["minutes"], max(0, 45 - used))
                if priority["minutes"] > first:
                    units.insert(
                        index, {**priority, "minutes": priority["minutes"] - first}
                    )
                if first:
                    units.insert(0, {**priority, "minutes": first})
        planned = 0
        for unit in units:
            if take <= 0:
                break
            if blocks:
                cursor += timedelta(minutes=break_minutes)
            left = min(take, unit["minutes"])
            while left and i < len(windows):
                start_at, stop_at = windows[i]
                cursor = max(cursor, start_at)
                available = int((stop_at - cursor).total_seconds() // 60)
                if available <= 0:
                    i += 1
                    continue
                size = min(left, available)
                finish = cursor + timedelta(minutes=size)
                if _owners is not None:
                    _owners.append(course.name)
                blocks.append(
                    dict(
                        start=cursor.strftime("%H:%M"),
                        end=finish.strftime("%H:%M"),
                        direction=unit["label"],
                    )
                )
                cursor = finish
                planned += size
                take -= size
                left -= size
        if take:
            reason += "，可用时段不足，剩余保留"
        changes.append(dict(course=course.name, minutes=planned, reason=reason))
    scheduled = {d.course.name for d, _, _ in partitions}
    for entry in remaining:
        if entry.course.name not in scheduled:
            changes.append(
                dict(
                    course=entry.course.name,
                    minutes=0,
                    reason="本次容量不足或临时优先，保留进度",
                )
            )
    return dict(
        day=today.isoformat(),
        blocks=blocks,
        changes=changes,
        total=sum(x["minutes"] for x in changes if isinstance(x, dict)),
    )
