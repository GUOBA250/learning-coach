"""Domain policies used by both the task producer and receipt consumer."""

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class Policy:
    lesson: str
    dimensions: tuple[str, ...]
    review: str


POLICIES = {
    "exam": Policy(
        "核对范围和讲义，先举例再练变式。接受纸笔结果，必要时追问关键步骤。",
        ("概念", "列式", "计算", "迁移"),
        "保留题号与下次回做",
    ),
    "self-study": Policy(
        "仅覆盖已确认看完的内容，先独立做题，作答后订正。",
        ("应用", "推导", "订正"),
        "按实际看过的范围复练",
    ),
    "fullstack": Policy(
        "同一例子解释动作与结果，再对应术语。算法交代时空复杂度及依据。",
        ("理解", "表达", "实现", "迁移", "保持"),
        "集中补讲后另行独立验收",
    ),
}


def policy(strategy, overrides=None):
    base = POLICIES[strategy]
    fields = dict(overrides or {})
    if "dimensions" in fields:
        fields["dimensions"] = tuple(fields["dimensions"])
    selected = Policy(**{**vars(base), **fields})
    if (
        not selected.lesson.strip()
        or not selected.review.strip()
        or not selected.dimensions
        or not all(isinstance(v, str) and v.strip() for v in selected.dimensions)
        or len(set(selected.dimensions)) != len(selected.dimensions)
    ):
        raise ValueError("invalid policy")
    return selected


def assess(strategy, evidence):
    result = dict.fromkeys(policy(strategy).dimensions, "待测")
    for item in evidence:
        if item["dimension"] not in result or not item["source"] or not item["answer"]:
            raise ValueError("evidence required")
        result[item["dimension"]] = item
    return result


def algorithm_review(
    today,
    *,
    correct,
    independent,
    full_code,
    tested,
    saw_solution,
    corrected,
    complexity,
    first=False,
):
    passed = (
        correct
        and independent
        and full_code
        and tested
        and not (first or saw_solution or corrected)
    )
    due = today + timedelta(days=1)
    while due.weekday() >= 5:
        due += timedelta(days=1)
    return {
        "in_queue": not passed,
        "next": None if passed else due.isoformat(),
        "complexity": complexity or "待测",
    }


def gaps(answers):
    pending = []
    for entry in answers:
        if entry["score"] not in (0, 1, 2):
            raise ValueError("score")
        if entry["score"] < 2 or entry.get("partial"):
            if not all(entry.get(k) for k in ("id", "question", "answer", "gap")):
                raise ValueError("incomplete review")
            pending.append(entry)
    return pending
