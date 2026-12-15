"""Copy personal Markdown profiles out of legacy skill folders without changing either installation."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .archive import digest, safe
from .common import lock

SKILLS = ("learning-coach", "exam-study-coach")
EXAMPLES = {"example.md", "template.md"}


def _legacy(source):
    root = Path(source).expanduser()
    if not root.is_dir() or root.is_symlink():
        raise ValueError("use a local skill collection")
    root = root.resolve()
    files = {}
    for skill in SKILLS:
        folder = safe(root, skill + "/profiles")
        if not folder.exists():
            continue
        if not folder.is_dir():
            raise ValueError("invalid profile directory")
        for path in sorted(folder.glob("*.md")):
            if path.name.startswith(".") or path.name.casefold() in EXAMPLES:
                continue
            name = str(path.relative_to(root))
            data = safe(root, name).read_bytes()
            if (
                len(data) > 2_000_000
                or not data.decode("utf8").strip()
                or b"\0" in data
            ):
                raise ValueError("invalid profile")
            files[skill + "/" + path.name] = digest(data)
    return root, files


def list_profiles(home):
    result = {}
    root = safe(home.resolve(), "profiles")
    for skill in SKILLS:
        for path in sorted(safe(root, skill).glob("*.md")):
            name = str(path.relative_to(root))
            result[name] = digest(safe(root, name).read_bytes())
    return result


def preview(home, source):
    root, incoming = _legacy(source)
    if home.resolve().is_relative_to(root) or root.is_relative_to(home.resolve()):
        raise ValueError("separate legacy source and runtime data")
    installed = list_profiles(home)
    files = []
    for key, value in incoming.items():
        state = (
            "new"
            if key not in installed
            else "unchanged"
            if installed[key] == value
            else "conflict"
        )
        files.append(dict(name=key, status=state, digest=value))
    return dict(
        token=digest(json.dumps(incoming, sort_keys=True).encode()), files=files
    )


def transfer(home, source, expected):
    plan = preview(home, source)
    if expected != plan["token"] or any(
        row["status"] == "conflict" for row in plan["files"]
    ):
        raise ValueError("review changed or conflicting profiles")
    root = Path(source).expanduser().resolve()
    target = safe(home.resolve(), "profiles")
    with lock(target), TemporaryDirectory(dir=target) as tmp:
        pending = []
        for row in plan["files"]:
            key = row["name"]
            skill, filename = key.split("/")
            data = safe(root, skill + "/profiles/" + filename).read_bytes()
            if digest(data) != row["digest"]:
                raise ValueError("legacy profile changed")
            out = safe(target, key)
            if out.exists():
                if digest(out.read_bytes()) != row["digest"]:
                    raise ValueError("personal profile changed")
                continue
            staged = Path(tmp) / str(len(pending))
            staged.write_bytes(data)
            staged.chmod(0o600)
            pending.append((staged, out))
        if preview(home, source)["token"] != expected:
            raise ValueError("profile collection changed")
        for staged, out in pending:
            out.parent.mkdir(mode=0o700, exist_ok=True)
            os.link(staged, out)
        verified = preview(home, source)
        if verified["token"] != expected or any(
            row["status"] != "unchanged" for row in verified["files"]
        ):
            raise ValueError("verify profile copies")
        return dict(
            copied=len(pending), verified=len(verified["files"]), token=expected
        )
