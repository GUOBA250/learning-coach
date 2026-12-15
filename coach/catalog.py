"""Persistent, revision-checked course definitions. Names are never file paths."""

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from packages.bridge.bridge import write_object

from .archive import digest
from .common import limits, lock
from .domains import policy
from .planner import Course, create


def parse_course(data):
    fields = dict(data)
    for key in ("deadline", "priority_until"):
        if isinstance(fields.get(key), str):
            fields[key] = date.fromisoformat(fields[key])
    return Course(**fields)


def name_key(value):
    if (
        not isinstance(value, str)
        or not value
        or value.strip() != value
        or len(value) > 100
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError("invalid name")
    return digest(value.encode())


@dataclass(frozen=True)
class Definition:
    course: Course
    route: str = ""
    source: str = ""
    tentative: bool = False
    start: date | None = None
    overrides: dict = field(default_factory=dict)
    support: dict = field(default_factory=dict)
    units: tuple = ()
    channels: dict = field(default_factory=dict)
    review_limit: int | None = None
    hook: str | None = None
    local_only: bool = True

    def __post_init__(self):
        name_key(self.course.name)
        name_key(self.route or self.course.name)
        policy(self.course.strategy, self.overrides)
        limits(self.support)
        if self.tentative and not self.course.deadline:
            raise ValueError("tentative date missing")
        if (
            self.start
            and self.course.priority_until
            and self.start > self.course.priority_until
        ):
            raise ValueError("invalid priority window")
        if self.units:
            if any(
                set(unit) != {"label", "minutes"}
                or type(unit["minutes"]) is not int
                or unit["minutes"] < 1
                or not unit["label"].strip()
                for unit in self.units
            ):
                raise ValueError("invalid unit")
            if sum(u["minutes"] for u in self.units) != self.course.minutes:
                raise ValueError("unit budget must equal course minutes")
        allowed = {
            "fullstack": {"oral", "algorithm", "project", "engineering"},
            "exam": {"paper", "oral_exam"},
            "self-study": {"video"},
        }[self.course.strategy]
        if (
            not isinstance(self.channels, dict)
            or set(self.channels)
            - {self.course.name, *(u["label"] for u in self.units)}
            or any(v not in allowed for v in self.channels.values())
        ):
            raise ValueError("map each study channel to an existing course or unit")
        if self.review_limit is not None and (
            type(self.review_limit) is not int or self.review_limit < 0
        ):
            raise ValueError("invalid maintenance budget")
        if self.hook and not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", self.hook):
            raise ValueError("invalid extension id")
        if type(self.local_only) is not bool or type(self.tentative) is not bool:
            raise ValueError("invalid policy flag")

    def as_json(self):
        result = json.loads(json.dumps(asdict(self), ensure_ascii=False, default=str))
        # Keep the byte representation of older private projections stable.
        if not self.course.priority_until_done:
            del result["course"]["priority_until_done"]
        return result

    @classmethod
    def parse(cls, data):
        fields = dict(data)
        fields["course"] = parse_course(fields["course"])
        if fields.get("start"):
            fields["start"] = date.fromisoformat(fields["start"])
        return cls(**fields)

    def prepare(self, goal, minutes, items, **extra):
        """Only the profile owner sets strategy and route. A lesson cannot override them."""
        if self.course.done:
            raise ValueError("course closed")
        fixed = {
            "subject": self.course.name,
            "strategy": self.course.strategy,
            "overrides": self.overrides,
            "support": self.support,
        }
        if fixed.keys() & extra.keys():
            raise ValueError("invalid override")
        return dict(**fixed, goal=goal, minutes=minutes, items=items, **extra)


class Catalog:
    def __init__(self, home):
        self.root = Path(home) / "courses"

    def path(self, name):
        return self.root / (name_key(name) + ".json")

    def history(self, name):
        path = self.path(name)
        if not path.exists():
            return []
        if path.is_symlink():
            raise ValueError("course symlink")
        data = json.loads(path.read_bytes())
        if data.get("version") != 1 or not data.get("versions"):
            raise ValueError("unsupported course version")
        if data["versions"][-1]["definition"]["course"]["name"] != name:
            raise ValueError("invalid course identity")
        return data["versions"]

    def get(self, name):
        versions = self.history(name)
        if not versions:
            raise ValueError("unknown course")
        return Definition.parse(versions[-1]["definition"])

    def list(self):
        records = []
        for path in sorted(self.root.glob("*.json")):
            if not re.fullmatch("[a-f0-9]{64}", path.stem) or path.is_symlink():
                raise ValueError("invalid course file")
            current = json.loads(path.read_bytes())["versions"][-1]
            name = current["definition"]["course"]["name"]
            if self.path(name) != path:
                raise ValueError("invalid course location")
            records.append(self.get(name))
        return sorted(records, key=lambda d: d.course.name)

    def register(
        self, *, definition=None, request=None, revision=0, evidence, approval=None
    ):
        if (definition is None) == (request is None) or not evidence.strip():
            raise ValueError("one course specification and its source are required")
        entry = Definition(create(request)) if request else Definition.parse(definition)
        name = entry.course.name
        with lock(self.root):
            versions = self.history(name)
            if revision != len(versions):
                raise ValueError("course changed, review latest revision")
            if versions and not (approval and approval.strip()):
                raise ValueError("approved changes only")
            versions.append(
                dict(definition=entry.as_json(), evidence=evidence, approval=approval)
            )
            write_object(self.path(name), dict(version=1, versions=versions))
        return dict(name=name, revision=len(versions), definition=entry.as_json())

    def restore_revision(self, name, number, revision, approval):
        versions = self.history(name)
        if not 1 <= number <= len(versions):
            raise ValueError("no such revision")
        return self.register(
            definition=versions[number - 1]["definition"],
            revision=revision,
            evidence=f"restore {number}",
            approval=approval,
        )
