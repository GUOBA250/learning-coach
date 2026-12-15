"""Plan a single next action from verified course, ledger and schedule data."""

from datetime import date
from pathlib import Path

from packages.bridge.bridge import Bridge, load_checker

from . import bootstrap, evidence, rules
from .archive import safe
from .catalog import Catalog

TRACKS = {
    "oral": (0, "chat"),
    "engineering": (0, "practice-room"),
    "project": (1, "WebStorm"),
    "algorithm": (2, "LeetCode"),
}
DEFAULT = {"fullstack": "oral", "exam": "paper", "self-study": "video"}


def match_exercise(row, task):
    key = row["库存键"]
    if key.startswith("ROOM/"):
        return key == "ROOM/" + task["id"]
    return (
        row["ID"].upper().replace("-", "") == "BBENG" + task["id"].upper()
        or row["题目"] == task["title"]
    )


def _due(root, day, channel, priority):
    checker = load_checker()
    name = checker.FILES[TRACKS[channel][0]]
    rows = checker.read_table(safe(root, name))
    selected = []
    for row in rows:
        if channel in ("oral", "engineering"):
            is_code = row["ID"].startswith("BB-ENG-") or row["库存键"].startswith(
                "ROOM/"
            )
            if is_code != (channel == "engineering"):
                continue
        if channel == "algorithm" and row["循环"] != "是":
            continue
        due = checker.recorded_date(row["复测日期"])
        previous = checker.recorded_date(row["最近冷测"])
        if (
            row["学习经历"] not in ("已练", "已讲")
            or due is None
            or due > day
            or previous
            and previous >= day
        ):
            continue
        selected.append(row)
    selected.sort(
        key=lambda row: (
            row["ID"] != priority,
            row["复测日期"],
            {"0": 0, "1": 1, "-": 2, "2": 3}.get(row["原评分"], 4),
        )
    )
    if priority and (not selected or selected[0]["ID"] != priority):
        raise ValueError("priority must refer to a due item in the selected channel")
    return name, selected


def select(home, workspace=None, priority=None, *, start, minutes, **options):
    owners = []
    courses = Catalog(home).list()
    plan = rules.plan(
        home, courses, start=start, minutes=minutes, _owners=owners, **options
    )
    result = dict(plan=plan, action="stop")
    if not plan["blocks"]:
        return result
    block = plan["blocks"][0]
    course = owners[0]
    definition = next(d for d in courses if d.course.name == course)
    strategy = definition.course.strategy
    channel = definition.channels.get(
        block["direction"], definition.channels.get(course, DEFAULT[strategy])
    )
    result.update(
        course=course, strategy=strategy, channel=channel, source=definition.source
    )
    if strategy != "fullstack":
        from .subject import due

        reviews = due(home, course, plan["day"])
        result["due_count"] = len(reviews)
        if reviews:
            result["review"] = reviews[0]
        if priority:
            raise ValueError("choose a question in the course materials")
        if channel == "video":
            result.update(
                action="confirm_self_study",
                surface="video",
                after="paper",
                instruction="先核对本人已看范围，再交接课堂。纸笔独立作答，先收结果，必要时再问过程。",
            )
        elif channel == "paper":
            result.update(
                action="verify_material",
                surface="paper",
                instruction="先核对教材和回做点。纸笔作答后先收结果，必要时追问关键步骤。",
            )
        else:
            result.update(
                action="verify_material",
                surface="chat",
                instruction="先核对课程材料和已学范围。",
            )
        return result
    if not workspace:
        raise ValueError("fullstack study needs a verified workspace")
    root = Path(workspace).resolve()
    day = date.fromisoformat(plan["day"])
    report = bootstrap.audit(root, day)
    result.update(
        snapshot=report["latest"],
        records=report["records"],
        surface=TRACKS[channel][1],
        pending_reviews=[
            {k: r[k] for k in ("id", "reference", "ledger")}
            for r in evidence.pending(root)
        ],
    )
    if (root / ".learning-coach-bridge/state.json").is_file():
        legacy = Bridge(root).status()
        result["check_legacy"] = dict(
            status=legacy["status"],
            pending=len(legacy.get("pending", [])),
            parked=len(legacy.get("parked_tasks", [])),
        )
        if legacy["status"] in ("teaching", "teaching_paused", "account_paused"):
            result.update(action="check_legacy")
            return result
    name, selected = _due(root, day, channel, priority)
    result.update(ledger=name, due_count=len(selected))
    if selected:
        item = selected[0]
        result.update(
            action="independent",
            item=item["ID"],
            title=item["题目"],
            due=item["复测日期"],
        )
        if channel == "algorithm":
            result["instruction"] = "先交完整代码，再口述时间和空间复杂度及依据。"
        if channel == "project":
            result["instruction"] = "先核实对应源码和本人贡献，复测前只发题面。"
    elif channel == "algorithm" and not report["allow_new_algorithm"]:
        result["action"] = "review_queue"
    else:
        result["action"] = "check_sources"
    return result


def guided(room, practice_root, prepare_room=False, launch=False, **options):
    from . import continuity, practice

    if (
        type(prepare_room) is not bool
        or type(launch) is not bool
        or (launch and not prepare_room)
    ):
        raise ValueError("choose whether to prepare the practice room")
    result = select(room.home.parent, **options)
    if result["action"] == "stop":
        return result
    pending = [
        row for row in continuity.pending(room) if row["subject"] == result["course"]
    ]
    result["lessons"] = pending
    if any(row["status"] != "imported" for row in pending):
        for key in ("item", "title", "due", "instruction"):
            result.pop(key, None)
        result["action"] = "check_lesson"
        return result
    if result["action"] != "independent" or result["channel"] != "engineering":
        return result
    root = Path(options["workspace"]).resolve()
    row = next(
        r
        for r in load_checker().read_table(safe(root, result["ledger"]))
        if r["ID"] == result["item"]
    )
    tasks = [t for t in practice.catalog() if match_exercise(row, t)]
    if len(tasks) != 1:
        result["action"] = "match_exercise"
        return result
    result["exercise"] = tasks[0]["id"]
    if prepare_room:
        reference = "/".join(
            (
                "study",
                result["course"],
                result["plan"]["day"],
                result["ledger"],
                result["item"],
            )
        )
        result["draft"] = practice.prepare(
            tasks[0]["id"], "independent", reference, root=practice_root, launch=launch
        )
    return result
