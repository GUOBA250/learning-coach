import re
from datetime import date

Json = dict
OUTCOMES = {
    "explained": "已讲解",
    "assisted_pass": "辅导后通过",
    "unresolved": "尚未理解",
}


def updated_row(row: Json, task: Json, result: Json, today: date, due: date) -> Json:
    changed = dict(row)
    old_due = (
        date.fromisoformat(row["复测日期"])
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["复测日期"])
        else None
    )
    changed["复测日期"] = (
        min(old_due, due).isoformat()
        if old_due and old_due > today
        else due.isoformat()
    )
    if row["学习经历"] in {"未讲", "待核"}:
        changed["学习经历"] = "已讲"
    outcome = OUTCOMES[result["outcome"]]
    changed["验收状态"] = f"{outcome}，待独立复测"
    if task["ledger"] == "算法台账.md":
        changed["循环"] = "是"
    marker = f"LCB:{task['task_id']}"
    before = row["验收状态"]
    changed["依据"] = (
        f"{row['依据']} {marker} 教学交接：{outcome}。原状态：{before}。LCB-DAY:{today.isoformat()}".strip()
    )
    return changed
