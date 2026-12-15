"""Snapshot a local installation. Restored routes, jobs and executable hooks stay inactive."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from packages.bridge.bridge import Bridge, write_object

from . import archive, profiles
from .continuity import detach
from .store import Journal
from .workflow import Classroom, lock

STATE = (
    "lessons",
    "courses",
    "changes",
    "practice",
    "activity",
    "rules",
    "assessments",
    "course-records",
)
INACTIVE = ("extensions", "outbox", "verified")
PRACTICE = ("**/*.js", "**/current", "**/*.json")
PROFILES = tuple("profiles/" + name + "/*.md" for name in profiles.SKILLS)


def copy_db(source, target):
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(target)) as dst,
    ):
        src.backup(dst)
        if dst.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise ValueError("invalid database")


def _index(source):
    result = {}
    for p in source.rglob("*"):
        if p.is_symlink():
            raise ValueError("unsafe bundle link")
        if p.is_file() and p != source / "bundle.json":
            name = str(p.relative_to(source))
            result[name] = archive.digest(archive.safe(source, name).read_bytes())
    return result


def verify(source):
    if source.is_symlink() or (source / "bundle.json").is_symlink():
        raise ValueError("unexpected archive link")
    source = source.resolve()
    meta = json.loads((source / "bundle.json").read_bytes())
    if (
        type(meta["version"]) is not int
        or meta["version"] not in (1, 2, 3)
        or meta["hashes"] != _index(source)
    ):
        raise ValueError("invalid or incomplete bundle contents")
    if "workspace/manifest.json" not in meta["hashes"]:
        raise ValueError("no workspace manifest")
    return meta


def _copy(root, patterns, output):
    copied = {}
    for pattern in patterns:
        for file in root.glob(pattern):
            name = str(file.relative_to(root))
            data = archive.safe(root, name).read_bytes()
            path = archive.safe(output, name)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_bytes(data)
            copied[name] = archive.digest(data)
    current = {
        str(f.relative_to(root)): archive.digest(
            archive.safe(root, str(f.relative_to(root))).read_bytes()
        )
        for pattern in patterns
        for f in root.glob(pattern)
    }
    if current != copied:
        raise ValueError("backup input changed during copy")


def _inactive(home, stage):
    dest = stage / "inactive"
    _copy(
        home,
        ("private-backup.json", *(directory + "/*.json" for directory in INACTIVE)),
        dest,
    )
    for config in (dest / "extensions").glob("*.json"):
        doc = json.loads(config.read_bytes())
        path = Path(doc["script"])
        if (
            not path.is_absolute()
            or path.suffix != ".py"
            or path.resolve() != path
            or not path.is_file()
        ):
            continue
        code = path.read_bytes()
        if archive.digest(code) == doc["sha256"]:
            config.with_suffix(".py.txt").write_bytes(code)


def bundle(workspace, home, destination, today, practice=None, *, after_snapshot=None):
    if destination.is_symlink() or home.is_symlink() or workspace.is_symlink():
        raise ValueError("unexpected backup link")
    home, workspace, destination = (
        home.resolve(),
        workspace.resolve(),
        destination.resolve(),
    )
    if destination.exists() or any(
        destination.is_relative_to(p) for p in (home, workspace)
    ):
        raise ValueError("destination must be new and external")
    if practice and (
        practice.is_symlink()
        or not practice.is_dir()
        or destination.is_relative_to(practice.resolve())
    ):
        raise ValueError("invalid practice directory")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock(home / "lessons"), TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp).resolve() / "bundle"
        stage.mkdir(mode=0o700)
        counts = archive.snapshot(workspace, stage / "workspace", today)
        _copy(home, tuple(d + "/*.json" for d in STATE) + PROFILES, stage / "state")
        for file in (stage / "state/lessons").glob("*.json"):
            lesson = json.loads(file.read_bytes())
            if (
                "workspace" in lesson
                and Path(lesson["workspace"]).resolve() != workspace
            ):
                raise ValueError("use a separate state directory for each workspace")
        if after_snapshot:
            after_snapshot(stage / "workspace")
        if (home / "journal.sqlite").exists():
            copy_db(archive.safe(home, "journal.sqlite"), stage / "journal.sqlite")
        if (home / "outbox").is_dir():
            with lock(home / "outbox"):
                _inactive(home, stage)
        else:
            _inactive(home, stage)
        if practice:
            _copy(practice.resolve(), PRACTICE, stage / "practice")
        version = (
            3
            if any(
                (stage / "state" / group).exists()
                for group in ("profiles", "course-records")
            )
            else 2
        )
        write_object(stage / "bundle.json", dict(version=version, hashes=_index(stage)))
        verify(stage)
        stage.rename(destination)
    return counts


def _target(stage, name, version):
    parts = Path(name).parts
    if name == "journal.sqlite":
        return stage / "state" / name
    if (
        len(parts) == 3
        and parts[0] == "state"
        and parts[1] in STATE
        and (parts[1] != "course-records" or version >= 3)
        and name.endswith(".json")
    ):
        return archive.safe(stage, name)
    if (
        len(parts) > 1
        and parts[0] == "practice"
        and (parts[-1] == "current" or name.endswith((".js", ".json")))
    ):
        return archive.safe(stage, name)
    if (
        version >= 3
        and len(parts) == 4
        and parts[:2] == ("state", "profiles")
        and parts[2] in profiles.SKILLS
        and parts[-1].endswith(".md")
    ):
        return archive.safe(stage, name)
    if version >= 2 and (
        name == "inactive/private-backup.json"
        or (
            len(parts) == 3
            and parts[0] == "inactive"
            and parts[1] in INACTIVE
            and name.endswith((".json", ".py.txt"))
        )
    ):
        return archive.safe(stage, name)
    raise ValueError("unknown recovery file")


def recover(source, destination):
    if destination.is_symlink():
        raise ValueError("unsafe restore")
    meta = verify(source)
    source, destination = source.resolve(), destination.resolve()
    if destination.exists() or destination.is_relative_to(source):
        raise ValueError("unsafe restore")
    destination.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp).resolve() / "offline"
        stage.mkdir(mode=0o700)
        home = stage / "state"
        home.mkdir(mode=0o700)
        workspace = stage / "workspace"
        for name, expected in meta["hashes"].items():
            if name.startswith("workspace/"):
                continue
            raw = archive.safe(source, name).read_bytes()
            if archive.digest(raw) != expected:
                raise ValueError("bundle checksum mismatch")
            path = _target(stage, name, meta["version"])
            path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
            if path.exists():
                raise ValueError("recovery file collision")
            path.write_bytes(raw)
        counts = archive.restore(source / "workspace", workspace)
        if verify(source) != meta:
            raise ValueError("bundle changed during restore")
        journal = Journal(home / "journal.sqlite")
        try:
            if journal.db.execute("pragma integrity_check").fetchone()[0] != "ok":
                raise ValueError("bad journal")
            detach(Classroom(home, journal))
        finally:
            journal.db.close()
        for file in (home / "lessons").glob("*.json"):
            item = json.loads(file.read_bytes())
            if "workspace" in item:
                item["workspace"] = str(destination / "workspace")
            item.pop("bindings", None)
            write_object(file, item)
        config = workspace / archive.BRIDGE / "config.json"
        if (stage / "practice").is_dir():
            (home / "restored-practice").write_text("1")
        if config.exists() or (workspace / archive.BRIDGE / "state.json").exists():
            Bridge(workspace).switch_account()
        stage.rename(destination)
    return counts
