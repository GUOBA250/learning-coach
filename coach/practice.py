"""The desktop and the host act on the same digest-addressed, local exercise draft."""

import json
import re
import subprocess
import time
from pathlib import Path
from uuid import UUID, uuid4

from packages.bridge.bridge import atomic_write, write_object

from .archive import digest, safe
from .common import lock

STANDARD = Path.home() / "Library/Application Support/LearningCoach/Practice"
SOURCES = Path(__file__).resolve().parent
MAX_CODE = 240_000
SHA = re.compile(r"[a-f0-9]{64}")
REQUEST = re.compile(r"(help|submit)-([a-f0-9]{64})\.js")


def managed_root(home):
    home = home.resolve()
    if home == (Path.home() / ".learning-coach").resolve():
        return STANDARD
    marker = home / "restored-practice"
    if (
        home.name == "state"
        and marker.is_file()
        and not marker.is_symlink()
        and marker.read_text() == "1"
    ):
        return home.parent / "practice"
    return home / "practice-room"


def snapshot_root(home, explicit=None):
    if explicit is not None:
        if (
            not isinstance(explicit, (str, Path))
            or not str(explicit).strip()
            or Path(explicit) == Path(".")
        ):
            raise ValueError("specify a practice directory")
        return Path(explicit)
    root = managed_root(home)
    return root if root.exists() or root.is_symlink() else None


def catalog():
    data = json.loads((SOURCES / "exercises.json").read_bytes())
    ids = set()
    for row in data:
        if (
            set(row)
            != {"id", "group", "title", "fn", "signature", "description", "rules"}
            or not re.fullmatch("[A-Z][A-Za-z0-9]{1,39}", row["id"])
            or row["id"] in ids
            or not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]*", row["fn"])
            or not row["rules"]
        ):
            raise ValueError("invalid practice catalog")
        ids.add(row["id"])
    return data


def _dir(root, meta):
    if (
        set(meta) != {"version", "exercise", "attempt", "mode", "reference"}
        or meta["version"] != 2
        or meta["mode"] not in ("practice", "independent")
        or meta["exercise"] not in {x["id"] for x in catalog()}
        or (meta["reference"] and not SHA.fullmatch(meta["reference"]))
        or str(UUID(meta["attempt"])) != meta["attempt"].lower()
    ):
        raise ValueError("unexpected exercise identity")
    return safe(root, meta["exercise"] + "/" + meta["attempt"])


def _read(root, meta):
    folder = _dir(root, meta)
    if json.loads(safe(folder, "session.json").read_bytes()) != meta:
        raise ValueError("session mismatch")
    raw = safe(folder, "draft.js").read_bytes()
    if len(raw) > MAX_CODE:
        raise ValueError("draft too large")
    return {**meta, "revision": digest(raw), "code": raw.decode()}


def _root(root):
    root = Path(root).expanduser()
    if root.is_symlink():
        raise ValueError("unexpected practice link")
    return root.resolve()


def view(root=STANDARD, include_code=False):
    base = _root(root)
    with lock(base):
        active = safe(base, "active.json")
        if not active.exists():
            return {"status": "unopened"}
        data = _read(base, json.loads(active.read_bytes()))
        if not include_code:
            del data["code"]
        return dict(status="ready", **data)


def prepare(exercise, mode, reference, root=STANDARD, launch=False):
    """Repeated setup of a lesson reopens its existing draft. A new reference creates a clean one."""
    base = _root(root)
    if (
        not isinstance(reference, str)
        or not reference.strip()
        or type(launch) is not bool
    ):
        raise ValueError("provide a stable local exercise reference")
    key = digest(reference.encode())
    meta = dict(
        version=2, exercise=exercise, attempt=str(uuid4()), mode=mode, reference=key
    )
    _dir(base, meta)
    with lock(base):
        prior = None
        for file in base.glob("*/*/session.json"):
            saved = json.loads(safe(base, str(file.relative_to(base))).read_bytes())
            if saved.get("reference") != key:
                continue
            if (
                prior
                or saved["exercise"] != exercise
                or saved["mode"] != mode
                or _dir(base, saved) != file.parent
            ):
                raise ValueError("exercise reference reused or ambiguous")
            prior = saved
        if prior:
            meta = prior
        folder = _dir(base, meta)
        if not prior:
            folder.mkdir(mode=0o700, parents=True)
            (folder / "draft.js").touch(mode=0o600, exist_ok=False)
            write_object(folder / "session.json", meta)
        state = _read(base, meta)
        del state["code"]
        atomic_write(safe(base, exercise + "/current"), meta["attempt"])
        write_object(safe(base, "active.json"), meta)
    if launch:
        app = SOURCES.parent / "CoachRoom.app"
        if not app.is_dir():
            app = SOURCES.parent / "room/dist/CoachRoom.app"
        if not app.is_dir():
            raise ValueError("draft ready, install the desktop room to open it")
        subprocess.run(
            ["open", str(app), "--args", "--practice-root", str(base)],
            check=True,
            timeout=20,
        )
    return dict(
        status="resumed" if prior else "created", open_requested=launch, **state
    )


def _report(folder, revision):
    path = safe(folder, "check-" + revision + ".json")
    if not path.exists():
        return ""
    data = path.read_text()
    report = json.loads(data)
    if report.get("revision") != revision or len(data) > 40_000:
        raise ValueError("report does not match code")
    return data


def _identity(key, raw, exercise=None):
    if exercise == "PromiseAll" and key.startswith("PromiseAll/"):
        key = key.removeprefix("PromiseAll/")
    return digest(key.encode() + b"\0" + raw)


def _entry(root, path):
    key = str(path.relative_to(root))
    raw = safe(root, key).read_bytes()
    if len(raw) > MAX_CODE:
        raise ValueError("invalid request size")
    kind = path.name.partition("-")[0]
    attempt = path.parent.name
    rev = digest(raw)
    entry = dict(
        attempt=attempt,
        kind=kind,
        code=raw.decode(),
        source=key,
        modified=path.stat().st_mtime_ns,
        revision=rev,
    )
    spec = safe(path.parent, "session.json")
    if not spec.exists() or not REQUEST.fullmatch(path.name):
        if spec.exists() and SHA.match(path.stem.partition("-")[2]):
            raise ValueError("invalid practice filename")
        ex = path.parent.parent.name if len(Path(key).parts) == 3 else None
        return dict(entry, id=_identity(key, raw, ex), status="legacy", exercise=ex)
    meta = json.loads(spec.read_bytes())
    if _dir(root, meta) != path.parent or path.stem != kind + "-" + rev:
        raise ValueError("submission changed or moved")
    request = safe(path.parent, "event-" + path.stem + ".json")
    if not request.exists():
        raise ValueError("incomplete request, retry the original action")
    event = json.loads(request.read_bytes())
    if (
        event["kind"] != kind
        or event["revision"] != rev
        or event["attempt"] != attempt
        or event["exercise"] != meta["exercise"]
        or event["version"] != 2
        or type(event["helped"]) is not bool
        or type(event["created"]) is not int
        or not isinstance(event["report"], str)
        or len(event["report"]) > 40_000
        or event["report"]
        and json.loads(event["report"]).get("revision") != rev
    ):
        raise ValueError("request metadata mismatch")
    first = safe(path.parent, "first.js").read_bytes()
    if digest(first) != event["first"]:
        raise ValueError("first attempt changed")
    return dict(
        entry,
        id=_identity(key, raw, meta["exercise"]),
        exercise=meta["exercise"],
        mode=meta["mode"],
        reference=meta["reference"],
        status="queued",
        first_revision=event["first"],
        changed_since_first=first != raw,
        helped_before=event["helped"],
        report=json.loads(event["report"]) if event["report"] else None,
        created=event["created"],
    )


def action(text, exercise, attempt, revision, root=STANDARD):
    """A typed request requires the exact revision last displayed by the caller."""
    if re.fullmatch(
        r"(?:我)?(?:写好了|好了|提交|提交答案|提交代码)[！!。]?", text.strip()
    ):
        kind = "submit"
    elif re.fullmatch(
        r"(?:我)?(?:求助|不会|卡住了|需要提示|帮我看看)[！!。]?", text.strip()
    ):
        kind = "help"
    else:
        raise ValueError("unrecognized action")
    base = _root(root)
    with lock(base):
        meta = json.loads(safe(base, "active.json").read_bytes())
        data = _read(base, meta)
        if (data["attempt"], data["exercise"], data["revision"]) != (
            attempt,
            exercise,
            revision,
        ):
            raise ValueError("exercise or draft changed, check the current revision")
        if kind == "submit" and not data["code"].strip():
            raise ValueError("empty submission")
        folder = _dir(base, meta)
        first = safe(folder, "first.js")
        if not first.exists():
            atomic_write(first, data["code"])
        name = kind + "-" + revision
        code = safe(folder, name + ".js")
        event = safe(folder, "event-" + name + ".json")
        if not event.exists():
            write_object(
                event,
                dict(
                    version=2,
                    exercise=exercise,
                    attempt=attempt,
                    kind=kind,
                    revision=revision,
                    first=digest(first.read_bytes()),
                    helped=any(folder.glob("help-*.js")),
                    report=_report(folder, revision),
                    created=int(time.time() * 1000),
                ),
            )
        if not code.exists():
            atomic_write(code, data["code"])
        item = _entry(base, code)
        status = safe(folder, "receipt-" + name + ".json")
        if status.exists():
            item["status"] = json.loads(status.read_bytes())["status"]
        return item


def _entries(root):
    paths = set(root.glob("*/*-*.js")) | set(root.glob("*/*/*-*.js"))
    for path in sorted(paths):
        if path.name.partition("-")[0] in ("submit", "help"):
            yield _entry(root, path)


def pending(root, home):
    root = _root(root)
    if not root.is_dir():
        return []
    with lock(root):
        entries = [
            item
            for item in _entries(root)
            if not safe(home.resolve(), "practice/" + item["id"] + ".json").exists()
        ]
        return sorted(entries, key=lambda item: item["modified"])


def acknowledge(root, home, ident, evidence, status="delivered"):
    if (
        not evidence.strip()
        or not SHA.fullmatch(ident)
        or status not in ("delivered", "assessed")
    ):
        raise ValueError("missing delivery evidence")
    root = _root(root)
    with lock(root):
        item = next((item for item in _entries(root) if item["id"] == ident), None)
        if not item:
            raise ValueError("unknown or changed submission")
        target = safe(home.resolve(), "practice/" + ident + ".json")
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        doc = (
            json.loads(target.read_bytes())
            if target.exists()
            else {"request": item, "history": []}
        )
        if doc["request"]["revision"] != item["revision"]:
            raise ValueError("evidence changed")
        history = doc["history"]
        if history and history[-1]["status"] == status:
            if history[-1]["evidence"] != evidence:
                raise ValueError("conflicting acknowledgement")
        else:
            if (
                status == "assessed"
                and (item["kind"] == "help" or not history)
                or status == "delivered"
                and history
            ):
                raise ValueError("record delivery before assessment")
            history.append(
                dict(status=status, evidence=evidence, at=int(time.time() * 1000))
            )
            write_object(target, doc)
        if item["status"] != "legacy":
            source = safe(root, item["source"])
            write_object(
                safe(source.parent, "receipt-" + source.stem + ".json"),
                dict(status=status, revision=item["revision"], kind=item["kind"]),
            )
        return ident
