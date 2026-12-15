"""Weekly evidence summary and improvement signals. Pure reporting until explicit closure."""

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from packages.bridge.bridge import load_checker
from packages.fullstack.assessment import ALGORITHM

from .archive import safe
from .evidence import checked_history

ZONE = ZoneInfo("Asia/Shanghai")


def _week(day):
    end = date.fromisoformat(day)
    start = end - timedelta(days=end.weekday())
    return start, end


def _in_week(timestamp, start, end):
    if not timestamp:
        return False
    value = datetime.fromisoformat(timestamp)
    return start <= value.astimezone(ZONE).date() <= end


def _attempts(workspace, start, end):
    root = Path(workspace).resolve()
    checker = load_checker()
    history, rows = checked_history(root)
    results = []
    for doc in reversed(history):
        event = doc["event"]
        when = date.fromisoformat(event["day"])
        if when > end:
            rows[event["ledger"], event["id"]] = doc["before"]
        elif when >= start:
            results.append(doc)
    boundary = end + timedelta(days=(7 - end.weekday()) + 4)
    next_items = sorted(
        (
            {"ledger": name, "id": key, "due": row["复测日期"]}
            for (name, key), row in rows.items()
            if (due := checker.recorded_date(row["复测日期"]))
            and due <= boundary
            and row["学习经历"] not in ("未讲", "待核")
        ),
        key=lambda i: (i["due"], i["id"]),
    )
    return sorted(results, key=lambda x: (x["event"]["day"], x["created"])), next_items


def classify(doc):
    attempt = doc["event"]
    if attempt["phase"] != "independent":
        return {
            "first_practice": "当堂练习",
            "partial": "局部验收",
            "assisted": "辅导练习",
        }[attempt["phase"]]
    if attempt["ledger"] == ALGORITHM:
        if not attempt["closed_book"] or attempt["first"]:
            return "未证实独立通过"
        return "独立通过" if doc["after"]["循环"] == "否" else "独立未过"
    return "独立通过" if attempt["score"] == 2 else "独立未过"


def signals(attempts):
    """Two matching documented gaps are a review trigger, not a permanent learner label."""
    groups = defaultdict(list)
    for doc in attempts:
        e = doc["event"]
        key = (e["ledger"], e["id"])
        if doc["pending"]:
            groups[key].append(e)
        elif classify(doc) == "独立通过":
            groups.pop(key, None)
    suggestions = []
    for (ledger, item), failures in groups.items():
        counts = Counter(f["gap"].strip() for f in failures)
        for gap, num in counts.items():
            if num < 2:
                continue
            suggestions.append(
                {
                    "ledger": ledger,
                    "id": item,
                    "gap": gap,
                    "sources": [
                        e["reference"] for e in failures if e["gap"].strip() == gap
                    ],
                    "action": "优先换例重教该缺口，然后回原题独立验证",
                    "measure": "下一学习日同一缺口能否独立解释或实现",
                }
            )
    return suggestions


def _changes(home, start, end):
    result = []
    for path in sorted((home / "changes").glob("*.json")):
        data = json.loads(safe(home, str(path.relative_to(home))).read_bytes())
        for event in data["history"]:
            if _in_week(event.get("at"), start, end):
                result.append(
                    dict(
                        id=data["id"], stage=event["stage"], evidence=event["evidence"]
                    )
                )
    return result


def _backup(home, start, end):
    confirmed = []
    failed = 0
    for file in (home / "verified").glob("*.json"):
        doc = json.loads(safe(home, str(file.relative_to(home))).read_bytes())
        if doc.get("last_check") == "failed":
            failed += 1
            continue
        if doc.get("restored") is True and _in_week(doc.get("at"), start, end):
            confirmed.append(doc["key"])
    return {
        "pending": len(list((home / "outbox").glob("*.json"))),
        "verified": len(set(confirmed)),
        "failed": failed,
    }


def _learning(home, workspace, start, end):
    lessons = []
    for file in (home / "lessons").glob("*.json"):
        state = json.loads(safe(home, str(file.relative_to(home))).read_bytes())
        if (
            state.get("status") != "imported"
            or state.get("task", {}).get("mode") == "independent"
        ):
            continue
        if (
            "workspace" in state
            and Path(state["workspace"]).resolve() != Path(workspace).resolve()
        ):
            continue
        day = state.get("study_day")
        if not (
            start <= date.fromisoformat(day) <= end
            if day
            else _in_week(state.get("imported_at"), start, end)
        ):
            continue
        counts = Counter(i["outcome"] for i in state["receipt"]["items"])
        lessons.append(
            {
                "subject": state["task"]["subject"],
                "items": dict(counts),
                "day": state.get("study_day"),
                "id": state["task"]["task_id"],
            }
        )
    return lessons


def summarize(home, journal, workspace, day):
    from . import activity, subject
    from .catalog import Catalog
    from .improvements import monitor

    start, end = _week(day)
    docs, next_items = _attempts(workspace, start, end)
    by_kind = Counter(classify(doc) for doc in docs)
    subjects = Counter(doc["event"]["ledger"] for doc in docs)
    pending = {}
    for doc in docs:
        e = doc["event"]
        key = (e["ledger"], e["id"])
        if doc["pending"]:
            pending[key] = {
                "ledger": e["ledger"],
                "id": e["id"],
                "gap": e["gap"],
                "next": doc["after"]["复测日期"],
            }
        elif classify(doc) == "独立通过":
            pending.pop(key, None)
    memory = journal.db.execute(
        "select scope,name,locked from memory where verified between ? and ? order by id",
        (start.isoformat(), end.isoformat()),
    ).fetchall()
    lessons = _learning(home, workspace, start, end)
    general = {}
    until = (end + timedelta(days=11 - end.weekday())).isoformat()
    for definition in Catalog(home).list():
        course = definition.course
        if course.strategy == "fullstack":
            continue
        rows = subject.history(home, course.name, end.isoformat())
        counts = Counter()
        for record in rows:
            if date.fromisoformat(record["day"]) < start:
                continue
            for item in record["items"]:
                label = {
                    "practice": "当堂练习",
                    "assisted": "辅导练习",
                    "taught": "已讲",
                    "unresolved": "待解决",
                }.get(item["phase"])
                counts[
                    label or ("独立通过" if item["outcome"] == "met" else "独立未过")
                ] += 1
        if counts:
            general[course.name] = dict(counts)
        if not course.done:
            next_items.extend(
                dict(ledger=course.name, id=i["id"], due=i["due"])
                for i in subject.scheduled(rows, until)
            )
    next_items.sort(key=lambda i: (i["due"], i["id"]))
    followup = monitor(home, workspace, day)
    return {
        "start": start.isoformat(),
        "day": end.isoformat(),
        "outcomes": dict(by_kind),
        "course_outcomes": general,
        "activity": activity.period(home, start.isoformat(), end.isoformat()),
        "by_ledger": dict(subjects),
        "gaps": list(pending.values()),
        "due": next_items,
        "signals": signals(docs),
        "observed": [
            item
            for item in followup["trials"]
            if item.get("observed", "") >= start.isoformat()
        ],
        "faults": followup["operations"],
        "memory": [dict(r) for r in memory],
        "changes": _changes(home, start, end),
        "backup": _backup(home, start, end),
        "lessons": lessons,
        "coverage": "仅统计已核对的新版作答和教学导入，旧档与未导入部分需另核。",
    }


def render(summary):
    def counts(data):
        return "、".join(f"{k} {v} 次" for k, v in data.items()) or "暂无已核记录"

    report = [
        f"## 学习周报 · {summary['start']} 至 {summary['day']}",
        f"- 学习主线　{counts(summary['by_ledger'])}",
        f"- 本人作答　{counts(summary['outcomes'])}",
    ]
    for name, outcomes in summary.get("course_outcomes", {}).items():
        report.append(f"- {name}　{counts(outcomes)}")
    taught = Counter()
    study = summary["activity"]
    if study["records"]:
        report.append(
            "- 净学习用时　"
            + "、".join(f"{name} {v} 分钟" for name, v in study["courses"].items())
            + f"。排除等待与休息等 {sum(study['excluded'].values())} 分钟。"
        )
    skipped = 0
    for item in summary["lessons"]:
        for key, n in item["items"].items():
            if key == "not_started":
                skipped += n
            else:
                taught[item["subject"]] += n
    report.append(f"- 课堂导入　{counts(taught)}。仍未讲 {skipped} 项。")
    gaps = summary["gaps"]
    report.append(
        "- 实答卡点　"
        + ("、".join(f"{g['id']}（{g['gap']}）" for g in gaps[:5]) or "本周未记新缺口")
    )
    due = summary["due"]
    report.append(
        "- 下周优先　"
        + (
            "、".join(f"{g['id']}（{g['due']} 到期）" for g in due[:5])
            or "暂无明确到期项，按科目计划核对"
        )
    )
    report.append(
        "- 教学调整　"
        + (
            "、".join(f"{s['id']} {s['action']}" for s in summary["signals"][:3])
            or "尚无重复卡点证据"
        )
    )
    report.append(
        "- 画像记录　"
        + ("、".join(m["name"] for m in summary["memory"][:6]) or "本周未记变动")
    )
    phase = {
        "proposed": "提议",
        "withdrawn": "撤回",
        "backed_up": "保留基线",
        "tested": "验证",
        "deployed": "部署",
        "observed": "效果回看",
        "reverted": "回退",
        "failed": "未通过",
    }
    report.append(
        "- 系统改进　"
        + (
            "、".join(
                f"{phase.get(c['stage'], '待核')}「{c['evidence']}」"
                for c in summary["changes"][-6:]
            )
            or "尚无已核变动"
        )
    )
    state = summary["backup"]
    if summary["observed"]:
        report.append(
            "- 调整后独立复测　"
            + "、".join(
                f"{item['id']}（{'通过' if item['outcome'] == 'passed' else '仍有缺口'}）"
                for item in summary["observed"]
            )
            + "。仅记录后续表现。"
        )
    if summary["faults"]:
        report.append(
            f"- 系统待查　有 {len(summary['faults'])} 个反复重试或恢复失败的备份任务。"
        )
    report.append(
        f"- 私库恢复核验　{state['verified']} 份已验证，{state['pending']} 份待重试，{state['failed']} 份复查失败。"
    )
    report.append(summary["coverage"])
    return "\n".join(report)


def weekly(home, journal, workspace, day, closed=False, commit=False):
    """Render a preview freely. Only confirmed full-day Friday closure may consume the marker."""
    end = date.fromisoformat(day)
    if commit and (end.weekday() != 4 or closed is not True):
        return {"status": "not_due"}
    if (
        commit
        and journal.db.execute("select 1 from reports where day=?", (day,)).fetchone()
    ):
        return {"status": "already_reported"}
    summary = summarize(home, journal, workspace, day)
    report = render(summary)
    if commit and not journal.friday(end, closed, report):
        return {"status": "already_reported"}
    return {
        "status": "recorded" if commit else "preview",
        "report": report,
        "summary": summary,
    }


def archived(journal, day):
    key = date.fromisoformat(day).isoformat()
    row = journal.db.execute(
        "select evidence from reports where day=?", (key,)
    ).fetchone()
    return dict(
        day=key, status="saved" if row else "missing", report=row[0] if row else None
    )
