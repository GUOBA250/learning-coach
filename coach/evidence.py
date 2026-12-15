"""Record a cold answer without promoting an assisted attempt. The Markdown row stays authoritative."""

import json
import re
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

from packages.bridge.bridge import (
    Bridge,
    atomic_write,
    load_checker,
    locate_rows,
    replace_current_row,
    write_object,
)
from packages.fullstack.assessment import ALGORITHM, transform

from .archive import digest, safe

FOLDER = ".learning-coach-evidence"


def _hash(obj):
    return digest(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    )


def _location(root, reference):
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError("stable event reference required")
    return safe(root, f"{FOLDER}/{digest(reference.encode())}.json")


def events(root):
    folder = root / FOLDER
    if folder.is_symlink():
        raise ValueError("unexpected evidence directory")
    for path in sorted(folder.glob("*.json")):
        if path.is_symlink():
            raise ValueError("unexpected evidence file")
        data = json.loads(path.read_bytes())
        if data["status"] == "committed":
            event = data["event"]
            if path != _location(root, event["reference"]) or data[
                "marker"
            ] != "LCE:" + _hash(event):
                raise ValueError("saved answer does not match the recorded evidence")
            yield data


def checked_history(workspace):
    """Audit the present ledger against all committed answers, then filter by report date."""
    root = Path(workspace).resolve()
    docs = sorted(events(root), key=lambda d: (d["event"]["day"], d["created"]))
    checker = load_checker()
    through = (
        max(date.today(), date.fromisoformat(docs[-1]["event"]["day"]))
        if docs
        else date.today()
    )
    if checker.audit(root, through)["errors"]:
        raise ValueError("verify subject records first")
    rows = {
        (ledger, row["ID"]): row
        for ledger in checker.FILES
        for row in checker.read_table(safe(root, ledger))
    }
    for doc in docs:
        e = doc["event"]
        row = rows.get((e["ledger"], e["id"]))
        if (
            not row
            or doc["marker"] not in row["依据"]
            or _hash(doc["before"]) != doc["row_hash"]
        ):
            raise ValueError("lost evidence link")
    return docs, rows


def _plan(root, event):
    checker = load_checker()
    ledger = event["ledger"]
    if ledger not in checker.FILES or safe(root, ledger).is_symlink():
        raise ValueError("invalid ledger")
    row = locate_rows(root, checker, ledger, [event["id"]])[event["id"]]
    marker = "LCE:" + _hash(event)
    if marker in row["依据"]:
        raise ValueError("existing evidence pointer, restore record before retrying")
    history = [
        doc
        for doc in events(root)
        if doc["event"]["id"] == event["id"] and doc["event"]["ledger"] == ledger
    ]
    history.sort(key=lambda d: d["created"])
    if ledger != ALGORITHM and "interval" not in event:
        cold = [doc for doc in history if doc["event"]["phase"] == "independent"]
        if cold and cold[-1]["after"]["最近冷测"] == row["最近冷测"]:
            effective = {**event, "interval": cold[-1]["interval"]}
        else:
            effective = event
    else:
        effective = event
    transition = transform(row, effective, marker, [doc["event"] for doc in history])
    return dict(
        status="prepared",
        event=event,
        marker=marker,
        before=row,
        row_hash=_hash(row),
        created=datetime.now(timezone.utc).isoformat(),
        **transition,
    )


def preview(workspace, event):
    root = Path(workspace).resolve()
    _location(root, event["reference"])
    return _plan(root, event)


def _save(root, doc):
    location = _location(root, doc["event"]["reference"])
    location.parent.mkdir(exist_ok=True, mode=0o700)
    write_object(location, doc)


def validate_update(root, checker, ledger, text, today):
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for name in checker.FILES:
            data = text.encode() if name == ledger else safe(root, name).read_bytes()
            (stage / name).write_bytes(data)
        errors = checker.audit(stage, today)["errors"]
        if errors:
            raise ValueError(errors)


def commit(workspace, event, expected):
    root = Path(workspace).resolve()
    checker = load_checker()
    location = _location(root, event["reference"])
    day = date.fromisoformat(event["day"])
    with Bridge(root).locked():
        if location.exists():
            doc = json.loads(location.read_bytes())
            if doc["event"] != event or doc["row_hash"] != expected:
                raise ValueError("event reference already used")
            if doc["status"] == "committed":
                return doc
        else:
            doc = _plan(root, event)
            if doc["row_hash"] != expected:
                raise ValueError("reviewed row changed")
            _save(root, doc)
        ledger = event["ledger"]
        path = safe(root, ledger)
        raw = path.read_bytes()
        current = locate_rows(root, checker, ledger, [event["id"]])[event["id"]]
        if current == doc["before"]:
            text = replace_current_row(raw.decode(), checker, doc["after"])
            validate_update(root, checker, ledger, text, day)
            if path.read_bytes() != raw:
                raise ValueError("concurrent edit")
            atomic_write(path, text)
        elif current != doc["after"]:
            raise ValueError("record conflict, keep original evidence")
        if checker.audit(root, day)["errors"]:
            raise ValueError("post-write validation failed")
        doc["status"] = "committed"
        _save(root, doc)
        return doc


def pending(workspace):
    root = Path(workspace).resolve()
    docs = sorted(events(root), key=lambda doc: doc["created"])
    pending = {}
    for doc in docs:
        e = doc["event"]
        group = (e["ledger"], e["id"])
        if doc["pending"] and not doc.get("remediation"):
            pending[group] = {
                k: e[k]
                for k in ("id", "ledger", "question", "answer", "gap", "reference")
            }
        elif e["phase"] == "independent":
            pending.pop(group, None)
    return list(pending.values())


def snapshot(workspace, day, reference, summary, next_action):
    root = Path(workspace).resolve()
    day = date.fromisoformat(day)
    if not all(
        isinstance(s, str) and s.strip() for s in (reference, summary, next_action)
    ):
        raise ValueError("incomplete closure")
    if any("<!--" in s or "\n" in s or "\r" in s for s in (summary, next_action)):
        raise ValueError("one line of plain text expected")
    with Bridge(root).locked():
        if load_checker().audit(root, day)["errors"]:
            raise ValueError("fix ledger first")
        if any(
            json.loads(p.read_bytes())["status"] != "committed"
            for p in (root / FOLDER).glob("*.json")
        ):
            raise ValueError("resolve prepared events before closure")
        path = safe(root, f"学习进度快照-{day.isoformat()}.md")
        marker = f"<!-- LCE-CLOSE {digest(reference.encode())} -->"
        block = f"{marker}\n- {summary}\n- 下次从{next_action}继续。\n"
        text = (
            path.read_text()
            if path.exists()
            else f"# 学习进度快照 · {day.isoformat()}\n"
        )
        if marker in text:
            if block not in text:
                raise ValueError("conflicting closure")
            return False
        atomic_write(path, text + "\n" + block)
        return True


def introduce(workspace, day, ledger, ident, title, source, inventory_key=None):
    """Register the source of a new question without assigning a grade."""
    root = Path(workspace).resolve()
    checker = load_checker()
    if ledger not in checker.FILES or not re.fullmatch(r"[\w.-]{1,120}", ident):
        raise ValueError("invalid ledger or identifier")
    if not all(
        isinstance(v, str) and v.strip() and not re.search(r"[|\r\n<>]", v)
        for v in (title, source, inventory_key or ident)
    ):
        raise ValueError("use plain title and source text")
    when = date.fromisoformat(day)
    with Bridge(root).locked():
        if checker.audit(root, when)["errors"]:
            raise ValueError("invalid current ledger")
        for name in checker.FILES:
            for existing in checker.read_table(safe(root, name)):
                if (
                    existing["ID"] == ident
                    or name == ledger
                    and existing["题目"] == title
                ):
                    raise ValueError("record exists, check aliases and coverage")
        algorithm = ledger == ALGORITHM
        if algorithm and len(checker.audit(root, when)["算法在循环"]) >= 5:
            raise ValueError("review the current algorithm queue before adding")
        path = safe(root, ledger)
        raw = path.read_bytes()
        row = [
            ident,
            title,
            "未讲",
            "未学",
            "-",
            "待核",
            "待核",
            "否" if algorithm else "不适用",
            inventory_key or ident,
            "待首次教学",
            source,
        ]
        text = raw.decode().replace(
            checker.END, "| " + " | ".join(row) + " |\n" + checker.END
        )
        validate_update(root, checker, ledger, text, when)
        if raw != path.read_bytes():
            raise ValueError("ledger changed")
        atomic_write(path, text)
        return ident


def review_lesson(room, workspace, subject, ledger, minutes, goal, references=None):
    from .catalog import Catalog
    from .improvements import trials_for

    records = [e for e in pending(workspace) if e["ledger"] == ledger]
    if references is not None:
        selected = {r["reference"]: r for r in records}
        if (
            len(set(references)) != len(references)
            or not set(references) <= selected.keys()
        ):
            raise ValueError("unknown or repeated review")
        records = [selected[k] for k in references]
    if not records:
        return {"status": "no_gaps"}
    if len(records) > 20:
        raise ValueError("choose at most 20 items for one review")
    items = [{k: e[k] for k in ("id", "question", "answer", "gap")} for e in records]
    refs = {e["id"]: e["reference"] for e in records}
    trials = trials_for(workspace, ledger, refs)
    catalog = Catalog(room.home.parent)
    course = catalog.get(subject) if catalog.path(subject).is_file() else None
    if course and (course.course.strategy != "fullstack" or course.course.done):
        raise ValueError("not an active fullstack course")
    return room.start(
        workspace=workspace,
        subject=subject,
        strategy="fullstack",
        mode="review",
        ledger=ledger,
        goal=goal,
        minutes=minutes,
        items=items,
        review_refs=refs,
        trials=trials,
        criteria=[v["instruction"] for v in trials],
        support=course.support if course else None,
        overrides=course.overrides if course else None,
    )


def link_review(root, state):
    """Called under the same ledger lock. A partly taught batch remains actionable."""
    refs = state.get("review_refs", {})
    for item in state["receipt"]["items"]:
        key = item["id"]
        if key not in refs or item["outcome"] not in ("explained", "assisted_pass"):
            continue
        path = _location(root, refs[key])
        doc = json.loads(path.read_bytes())
        event = doc["event"]
        if (
            event["id"] != key
            or event["ledger"] != state["ledger"]
            or doc["status"] != "committed"
        ):
            raise ValueError("review identity changed")
        doc["remediation"] = {
            "task_id": state["task"]["task_id"],
            "segment_id": state["receipt"]["sources"][key],
            "outcome": item["outcome"],
        }
        _save(root, doc)
