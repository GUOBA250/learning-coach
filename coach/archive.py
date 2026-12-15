"""Local-only snapshots. Restore into a new workspace, never over live records."""

import hashlib
import json
import tempfile
from datetime import date
from pathlib import Path

from packages.bridge.bridge import load_checker

BRIDGE = ".learning-coach-bridge"
MANIFEST = "manifest.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def course_indexes(root):
    """Local course providers register their own indexes, including past courses."""
    root = root.resolve()
    folder = safe(root, BRIDGE)
    indexes = set()
    for file in sorted(folder.glob("*-courses.json")):
        source = safe(root, str(file.relative_to(root)))
        mapping = json.loads(source.read_bytes())
        if not isinstance(mapping, dict):
            raise ValueError("expected a local course index map")
        for key, name in mapping.items():
            if not key.strip() or not isinstance(name, str):
                raise ValueError("invalid course index entry")
            index = safe(root, name)
            if (
                index.name != "index.md"
                or len(Path(name).parts) < 2
                or any(p.startswith(".") for p in Path(name).parts)
                or not index.is_file()
            ):
                raise ValueError("invalid local course index")
            indexes.add(name)
    return indexes


def inventory(root, today):
    checker = load_checker()
    root = root.resolve()
    for name in (*checker.FILES, BRIDGE + "/state.json"):
        safe(root, name)
    report = checker.audit(root, today)
    if report["errors"]:
        raise ValueError(report["errors"])
    files = set(checker.FILES)
    counts = {name: len(checker.read_table(root / name)) for name in files}
    for pattern in (
        "学习进度快照-*.md",
        "学习配置/**/*.md",
        "学习配置/**/*.sql",
        "AGENTS.md",
        BRIDGE + "/**/*.json",
        BRIDGE + "/pages/*.png",
        "手写/*.js",
        ".learning-coach-evidence/*.json",
    ):
        files.update(str(p.relative_to(root)) for p in root.glob(pattern))
    state = root / BRIDGE / "state.json"
    if state.exists() and json.loads(state.read_bytes())["schema_version"] != 1:
        raise ValueError("unsupported bridge version")
    files.update(course_indexes(root))
    return sorted(files), counts


def safe(root, name):
    path = root / name
    if (
        not name
        or str(Path(name)) != name
        or Path(name).is_absolute()
        or "\\" in name
        or ".." in Path(name).parts
        or path.resolve() != path
        or name == MANIFEST
    ):
        raise ValueError("invalid archive path")
    return path


def snapshot(root, target, today):
    if root.is_symlink() or target.is_symlink():
        raise ValueError("linked backup directory")
    root, target = root.resolve(), target.resolve()
    if target.is_relative_to(root) or target.exists():
        raise ValueError("use a new external destination")
    paths, counts = inventory(root, today)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "snapshot"
        stage.mkdir(mode=0o700)
        hashes = {}
        for name in paths:
            data = safe(root, name).read_bytes()
            hashes[name] = digest(data)
            out = safe(stage, name)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        if inventory(stage, today) != (paths, counts) or inventory(root, today) != (
            paths,
            counts,
        ):
            raise ValueError("inventory changed")
        if any(digest(safe(root, k).read_bytes()) != v for k, v in hashes.items()):
            raise ValueError("source changed")
        meta = {
            "version": 1,
            "date": today.isoformat(),
            "counts": counts,
            "hashes": hashes,
        }
        (stage / MANIFEST).write_text(
            json.dumps(meta, ensure_ascii=False, sort_keys=True)
        )
        stage.rename(target)
    return counts


def restore(source, target):
    if source.is_symlink() or target.is_symlink() or (source / MANIFEST).is_symlink():
        raise ValueError("linked recovery path")
    source, target = source.resolve(), target.resolve()
    meta = json.loads((source / MANIFEST).read_bytes())
    if meta["version"] != 1 or target.exists() or target.is_relative_to(source):
        raise ValueError("unsafe restore")
    today = date.fromisoformat(meta["date"])
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "restored"
        stage.mkdir(mode=0o700)
        for name, expected in meta["hashes"].items():
            data = safe(source, name).read_bytes()
            if digest(data) != expected:
                raise ValueError("checksum mismatch")
            out = safe(stage, name)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        if inventory(stage, today) != (sorted(meta["hashes"]), meta["counts"]):
            raise ValueError("ledger mismatch")
        stage.rename(target)
    return meta["counts"]
