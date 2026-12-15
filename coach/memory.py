"""Scoped teaching memory. Cross-course suggestions are explicit trials, never grades."""

import re
from datetime import date, timedelta

from .rules import concept

SENSITIVE = re.compile(
    r"(/Users/|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|\b1[3-9]\d{9}\b|github_pat_|\bgh[pousr]_|\bsk-[\w-]{20}|-----BEGIN .*KEY-----|://[^\s/@]+:[^\s/@]+@)"
)


def share(journal, source_id, target, method, relation, evidence, day):
    """Cross-course reuse is restricted to a tested presentation method."""
    when = date.fromisoformat(day)
    if (
        not all(
            isinstance(s, str) and s.strip()
            for s in (target, method, relation, evidence)
        )
        or target == "*"
    ):
        raise ValueError("cross-subject rationale and evidence required")
    if len(method) > 180 or SENSITIVE.search(method):
        raise ValueError("only concise, non-sensitive methods may be reused")
    with journal.db as db:
        db.execute("begin immediate")
        original = db.execute(
            "select subject from memory where id=?", (source_id,)
        ).fetchone()
        if not original or original[0] in (target, "*"):
            raise ValueError("invalid source")
        fact = next(
            (f for f in journal.recall(original[0], when) if f["id"] == source_id), None
        )
        if (
            not fact
            or fact["scope"] == "history"
            or fact["locked"]
            or fact["source"].startswith(("LC2/", "LCE:"))
        ):
            raise ValueError("outdated or non-transferable source")
        cursor = db.execute(
            """insert into transfer(source_id,target,method,relation,evidence,day)
                              values(?,?,?,?,?,?)""",
            (source_id, target, method, relation, evidence, when.isoformat()),
        )
        return cursor.lastrowid


def evaluate(journal, trial, helped, evidence, day):
    if type(helped) is not bool or not evidence.strip():
        raise ValueError("observed outcome required")
    when = date.fromisoformat(day).isoformat()
    with journal.db as db:
        db.execute("begin immediate")
        current = db.execute("select day from transfer where id=?", (trial,)).fetchone()
        latest = db.execute(
            "select day from transfer_result where trial=? order by id desc limit 1",
            (trial,),
        ).fetchone()
        if not current or when < (latest or current)["day"]:
            raise ValueError("invalid trial or date")
        db.execute(
            "insert into transfer_result(trial,helped,evidence,day) values(?,?,?,?)",
            (trial, int(helped), evidence, when),
        )
    return "effective" if helped else "stopped"


def suggestions(journal, subject, today):
    rows = journal.db.execute(
        """select t.*, m.subject as original, r.helped as helped
         from transfer t join memory m on m.id=t.source_id
         left join transfer_result r on r.id=(select max(id) from transfer_result
             where trial=t.id and day<=?)
         where t.target=? and t.day<=? order by t.id""",
        (today.isoformat(), subject, today.isoformat()),
    )
    result = []
    for row in rows:
        if row["helped"] == 0:
            continue
        if not any(
            item["id"] == row["source_id"]
            for item in journal.recall(row["original"], today)
        ):
            continue
        result.append(
            {
                "trial": row["id"],
                "method": row["method"],
                "state": "effective" if row["helped"] else "trial",
            }
        )
    return result


def context(journal, subject, today, ids=(), trials=()):
    """Only explicitly selected items enter the outbound lesson preview."""
    if len(ids) + len(trials) > 6:
        raise ValueError("select no more than six teaching cues")
    current = {f["id"]: f for f in journal.recall(subject, today)}
    transfer = {f["trial"]: f for f in suggestions(journal, subject, today)}
    selected = []
    for key in ids:
        f = current.get(key)
        if not f or f["scope"] == "history":
            raise ValueError("unavailable or historical memory")
        text = f["value"]
        if not isinstance(text, str) or len(text) > 180 or SENSITIVE.search(text):
            raise ValueError("select shorter, non-sensitive classroom material")
        selected.append(text)
    for key in trials:
        if key not in transfer:
            raise ValueError("unavailable trial")
        selected.append("教学方式建议，需核实效果：" + transfer[key]["method"])
    return selected


def history(journal, subject, name):
    rows = journal.db.execute(
        "select * from memory where subject=? and lc_concept(name)=? order by id",
        (subject, concept(name)),
    )
    return [dict(row) for row in rows]


def _note(journal, subject, name, source, value, day, scope):
    """A short-lived pointer, backed by evidence kept outside the model context."""
    earlier = journal.db.execute(
        "select id from memory where subject=? and source=? and name=?",
        (subject, source, name),
    ).fetchone()
    if earlier:
        return earlier["id"]
    active = [
        r for r in journal.recall(subject, day) if concept(r["name"]) == concept(name)
    ]
    if any(row["locked"] for row in active):
        return None
    later = journal.db.execute(
        "select max(verified) from memory where subject=? and name=?", (subject, name)
    ).fetchone()[0]
    if later and later > day.isoformat():
        return None
    return journal.remember(
        scope, subject, name, value, source, day, 0.8, day + timedelta(days=30)
    )


def capture_lesson(journal, state):
    if state["status"] != "imported":
        raise ValueError("wait for subject review")
    task = state["task"]
    day = date.fromisoformat(state["study_day"])
    saved = []
    for item in state["receipt"]["items"]:
        if item["outcome"] not in ("explained", "assisted_pass", "unresolved"):
            continue
        key = item["id"]
        source_id = state["receipt"].get("sources", {}).get(key, task["segment_id"])
        source = "LC2/" + source_id + "/" + key
        if "ledger" in state:
            name = "复测跟进/" + state["ledger"] + "/" + key
            scope = "topic"
        else:
            name = "课堂续接/" + task["task_id"] + "/" + key
            scope = "lesson"
        summary = "本课有辅导记录，独立表现待核。"
        if item["gap"].strip():
            summary += "卡点为 " + item["gap"].strip()[:70] + "。"
        if item["next_step"].strip():
            summary += "后续 " + item["next_step"].strip()[:65]
        saved.append(_note(journal, task["subject"], name, source, summary, day, scope))
    return [v for v in saved if v is not None]


def capture_attempt(journal, subject, doc):
    if doc["status"] != "committed":
        raise ValueError("not committed")
    e = doc["event"]
    day = date.fromisoformat(e["day"])
    name = "复测跟进/" + e["ledger"] + "/" + e["id"]
    if doc["pending"]:
        value = (
            "待跟进缺口 "
            + e["gap"].strip()[:95]
            + "。复测日期 "
            + doc["after"]["复测日期"]
        )
    elif e["phase"] == "independent":
        value = "已记录新的独立尝试。按当前台账复核结果及下次复测日期。"
    else:
        value = "最近记录为当堂、辅导或局部练习，独立结果按台账核实。"
    return _note(journal, subject, name, doc["marker"], value, day, "topic")
