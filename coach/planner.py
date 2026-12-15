import re
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Course:
    name: str
    strategy: str
    goal: str
    minutes: int
    deadline: date | None = None
    gap: float | None = None
    priority_until: date | None = None
    done: bool = False
    value: float = 1.0
    priority_until_done: bool = False

    def __post_init__(self):
        if (
            self.strategy not in {"exam", "fullstack", "self-study"}
            or not self.goal.strip()
        ):
            raise ValueError("unknown strategy or missing goal")
        if (
            not self.name.strip()
            or type(self.done) is not bool
            or type(self.priority_until_done) is not bool
            or (self.priority_until_done and self.priority_until is not None)
            or type(self.minutes) is not int
            or not 0 < self.minutes <= 1440
            or type(self.value) not in (int, float)
            or not 0.1 <= self.value <= 10
            or self.gap is not None
            and not 0 <= self.gap <= 1
        ):
            raise ValueError("invalid budget or gap")


def create(request):
    match = re.fullmatch(
        r"(?:创建|新增)(.+?)教练[，, ]+目标(.+?)[，, ]+(?:每天|每日)(\d+)分钟(?:[，, ]+截止(\d{4}-\d\d-\d\d))?",
        request.strip(),
    )
    if not match:
        raise ValueError("示例：创建英语教练，目标阅读提升，每天25分钟，截止2027-03-01")
    name, goal, minutes, due = match.groups()
    return Course(
        name, "exam", goal, int(minutes), date.fromisoformat(due) if due else None
    )


def rank(c, today):
    urgent = c.priority_until_done or (
        c.priority_until is not None and today <= c.priority_until
    )
    days = (
        max(1, (c.deadline - today).days)
        if c.deadline and (urgent or today <= c.deadline)
        else 365
    )
    return urgent, c.value * (1 + (c.gap or 0)) / days


def plan(courses, today, minutes, energy=1, direct=None, rest=False):
    if not 0 <= energy <= 1 or minutes < 0:
        raise ValueError("invalid capacity")
    if rest or not energy:
        return []
    active = [c for c in courses if not c.done and (direct is None or c.name == direct)]
    if direct and len(active) != 1 or len({c.name for c in active}) != len(active):
        raise ValueError("missing or ambiguous course")

    remaining = int(minutes * energy)
    blocks = []
    for course in sorted(active, key=lambda c: rank(c, today), reverse=True):
        if not remaining:
            break
        take = min(course.minutes, remaining)
        reason = (
            "指定直达"
            if direct
            else "临时优先"
            if rank(course, today)[0]
            else "截止日期和目标差距"
        )
        blocks.append(
            {
                "course": course.name,
                "minutes": take,
                "reason": reason,
                "gap": course.gap if course.gap is not None else "待测",
            }
        )
        remaining -= take
    return blocks
