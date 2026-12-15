"""Domain transformations for a reviewed answer. No file or transport dependencies."""

import re
from datetime import date, timedelta

INTERVALS = (1, 3, 7, 15)
ALGORITHM = "算法台账.md"


def next_day(day, delay=1, weekdays=(0, 1, 2, 3, 4)):
    if not weekdays or any(type(x) is not int or x not in range(7) for x in weekdays):
        raise ValueError("invalid study week")
    target = day + timedelta(days=delay)
    while target.weekday() not in weekdays:
        target += timedelta(days=1)
    return target.isoformat()


def cold_review(day, score, interval, weekdays):
    if type(score) is not int or score not in (0, 1, 2):
        raise ValueError("cold assessment requires 0, 1 or 2")
    if interval is not None and interval not in INTERVALS:
        raise ValueError("unknown review interval")
    if score < 2:
        return (1 if score == 0 else interval), next_day(day, 1, weekdays)
    if interval == 15:
        return None, "不适用"
    advanced = INTERVALS[INTERVALS.index(interval) + 1] if interval else 1
    return advanced, next_day(day, advanced, weekdays)


def _code(event, day, weekdays):
    required = (
        "correct",
        "full_code",
        "closed_book",
        "tested",
        "saw_solution",
        "corrected",
        "first",
    )
    if any(type(event.get(k)) is not bool for k in required):
        raise ValueError("record code, independence and test evidence separately")
    if event["tested"] and not event.get("test_evidence", "").strip():
        raise ValueError("test output required")
    if event["closed_book"] and not event.get("declaration", "").strip():
        raise ValueError("explicit independence declaration required")
    if event["correct"] and not (event["full_code"] and event["tested"]):
        raise ValueError("correctness requires full tested code")
    passed = (
        event["correct"]
        and event["closed_book"]
        and event["phase"] == "independent"
        and not any(event[k] for k in ("saw_solution", "corrected", "first"))
    )
    if event["phase"] == "independent" and (
        event["saw_solution"] or event["corrected"] or event.get("hints")
    ):
        raise ValueError("separate assisted rewriting from the first attempt")
    return passed, "不适用" if passed else next_day(day, 1, weekdays)


def transform(row, event, marker, prior=()):
    day = date.fromisoformat(event["day"])
    phase = event["phase"]
    weekdays = event.get("weekdays", (0, 1, 2, 3, 4))
    if phase not in {"independent", "assisted", "first_practice", "partial"}:
        raise ValueError("queries, demonstrations and rest cannot be assessed")
    if event.get("fatigue") or event.get("invalid_question"):
        raise ValueError("defer assessment")
    if any(
        not isinstance(event.get(k), str) or not event[k].strip()
        for k in ("question", "answer", "source", "judgement", "id", "ledger")
    ):
        raise ValueError("missing actual answer or assessment evidence")
    if (
        row["ID"] != event["id"]
        or row["学习经历"] in ("未讲", "待核")
        and phase == "independent"
    ):
        raise ValueError("unverified prior learning")
    if phase == "independent" and event.get("hints"):
        raise ValueError("record assistance separately")
    teaching_days = re.findall(r"LCB-DAY:(\d{4}-\d{2}-\d{2})", row["依据"])
    if phase=="independent" and any(date.fromisoformat(taught)>=day for taught in teaching_days):
        raise ValueError("assess independently on a later study day")
    if (
        phase == "independent"
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["最近冷测"])
        and date.fromisoformat(row["最近冷测"]) > day
    ):
        raise ValueError("older result cannot replace current evidence")
    if any(e["day"] > event["day"] for e in prior):
        raise ValueError("out-of-order evidence")
    if phase == "independent" and any(
        e["day"] == event["day"] and e["phase"] in {"assisted", "first_practice"}
        for e in prior
    ):
        raise ValueError("same-day assistance is not a cold assessment")
    changed = dict(row)
    next_interval = None
    pending = False
    if event["ledger"] == ALGORITHM:
        if event.get("score") is not None:
            raise ValueError("algorithms do not receive oral scores")
        passed, due = _code(event, day, weekdays)
        if passed and any(
            e["day"] == event["day"] and e.get("correct") is False for e in prior
        ):
            raise ValueError("same-day correction must remain queued")
        changed.update(
            学习经历="已练",
            复测日期=due,
            循环="否" if passed else "是",
            验收状态="独立复默通过" if passed else "待复默",
        )
        if phase == "independent" and event["closed_book"]:
            changed["最近冷测"] = day.isoformat()
        pending = not event["correct"] or event.get("complexity_status") == "unresolved"
        label = changed["验收状态"]
    elif phase == "independent":
        score = event.get("score")
        if event.get("partial"):
            raise ValueError("use a partial assessment for incomplete coverage")
        if (
            event.get("implementation")
            and score == 2
            and not (
                event.get("tested") is True
                and event.get("full_code") is True
                and event.get("declaration")
                and event.get("test_evidence")
            )
        ):
            raise ValueError(
                "implementation needs submitted code, closed-book and test evidence"
            )
        next_interval, due = cold_review(day, score, event.get("interval"), weekdays)
        label = f"独立复测 {score}/2"
        changed.update(
            原评分=str(score), 最近冷测=day.isoformat(), 复测日期=due, 验收状态=label
        )
        pending = score < 2 or bool(event.get("self_report_partial"))
    else:
        if phase == "partial" and not event.get("scope"):
            raise ValueError("identify the tested sub-question")
        if event.get("score") is not None and (
            type(event["score"]) is not int or event["score"] not in (0, 1, 2)
        ):
            raise ValueError("invalid practice score")
        label = {
            "assisted": "辅导后练习",
            "first_practice": "当堂练习",
            "partial": "局部验收",
        }[phase]
        if phase != "partial":
            if row["学习经历"] in ("未讲", "待核"):
                changed["学习经历"] = "已讲"
            changed["验收状态"] = label + "，待独立复测"
            due = next_day(day, 1, weekdays)
            if (
                not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["复测日期"])
                or row["复测日期"] > day.isoformat()
            ):
                changed["复测日期"] = (
                    min(row["复测日期"], due)
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["复测日期"])
                    else due
                )
        pending = event.get("score") in (0, 1) or bool(event.get("self_report_partial"))
    if pending and not event.get("gap", "").strip():
        raise ValueError("describe the actual gap")
    changed["依据"] = f"{row['依据']} {marker} {day.isoformat()} {label}。".strip()
    return {"after": changed, "pending": pending, "interval": next_interval}
