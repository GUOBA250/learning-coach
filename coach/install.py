"""Install a verified subset of the distribution and switch versions atomically."""

import json
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from .archive import digest, safe
from .common import lock
from .runtime_assets import ASSETS

SOURCE = Path(__file__).resolve().parents[1]
VERSION = re.compile(r"\d+\.\d+\.\d+(-[a-z0-9.]+)?")
COMMON = "__init__ activity archive bootstrap catalog common domains entry evidence extensions install local operations planner profiles rules runtime_assets schedule subject".split()
ADDITIONAL = "__main__ adaptation assessment backup continuity improvements materials memory migration native portable practice recovery retrospective runner session store vault workflow".split()
PACKAGES = (
    "packages/__init__.py",
    "packages/bridge/__init__.py",
    "packages/bridge/bridge.py",
    "packages/fullstack/__init__.py",
    "packages/fullstack/assessment.py",
    "packages/fullstack/ledger.py",
    "packages/exam/__init__.py",
)
APP = (
    "Info.plist",
    "MacOS/CoachRoom",
    "Resources/app.js",
    "Resources/index.html",
    "Resources/exercises.json",
    "Resources/Vue-LICENSE",
    "_CodeSignature/CodeResources",
)


def _files(folder):
    hashes = {}
    for p in folder.rglob("*"):
        if p.is_symlink():
            raise ValueError("release link not allowed")
        if not p.is_file() or p == folder / "release.json":
            continue
        if p.parent.name == "__pycache__" and p.suffix == ".pyc":
            continue
        hashes[str(p.relative_to(folder))] = digest(p.read_bytes())
    return hashes


def validate(folder, name):
    if folder.is_symlink() or folder.parent.is_symlink() or not folder.is_dir():
        raise ValueError("invalid release location")
    marker = folder / "release.json"
    if marker.is_symlink() or not marker.is_file():
        raise ValueError("incomplete release")
    doc = json.loads(marker.read_bytes())
    if (
        doc.get("format") != 1
        or doc["mode"] not in ("lite", "full")
        or not VERSION.fullmatch(doc["version"])
        or name != doc["version"] + "-" + doc["mode"]
        or _files(folder) != doc["hashes"]
    ):
        raise ValueError("invalid release or modified runtime")
    for file in (
        "coach/__main__.py",
        "skills/coach-core/SKILL.md",
        "skills/learning-coach/SKILL.md",
        "skills/exam-study-coach/SKILL.md",
    ):
        if file not in doc["hashes"]:
            raise ValueError("missing entry point")
    if doc["mode"] == "full":
        contents = folder / "CoachRoom.app/Contents"
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        if (
            info.get("CFBundleIdentifier") != "org.learningcoach.room"
            or info.get("CFBundleExecutable") != "CoachRoom"
            or info.get("CFBundleShortVersionString") != doc["version"].split("-")[0]
            or (contents / "Resources/exercises.json").read_bytes()
            != (folder / "coach/exercises.json").read_bytes()
            or not os.access(contents / "MacOS/CoachRoom", os.X_OK)
        ):
            raise ValueError("desktop application does not match the release")
        subprocess.run(
            [
                "codesign",
                "--verify",
                "--deep",
                "--strict",
                str(folder / "CoachRoom.app"),
            ],
            check=True,
            capture_output=True,
        )
    return doc


def activate(home, name):
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", name) or name in {".", ".."}:
        raise ValueError("invalid release")
    with lock(home / "releases"):
        folder = home / "releases" / name
        validate(folder, name)
        current = home / "current"
        if current.exists() and not current.is_symlink():
            raise ValueError("current is not a managed version pointer")
        previous = os.readlink(current) if current.is_symlink() else None
        pointer = home / (".next-" + str(uuid4()))
        pointer.symlink_to(Path("releases") / name)
        try:
            os.replace(pointer, current)
        finally:
            pointer.unlink(missing_ok=True)
        return previous


def _copy(stage, source, output=None):
    original = safe(SOURCE, source)
    target = safe(stage, output or source)
    if not original.is_file() or target.exists():
        raise ValueError("missing or colliding runtime file")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, target)
    target.chmod(0o755 if source.endswith("/MacOS/CoachRoom") else 0o644)


def assemble(stage, mode, version=None):
    available = safe(SOURCE, "VERSION").read_text().strip()
    version = version or available
    if (
        mode not in ("lite", "full")
        or not VERSION.fullmatch(version)
        or version != available
    ):
        raise ValueError("use the version supplied by this distribution")
    if stage.exists() or stage.is_symlink():
        raise ValueError("new build directory required")
    stage.mkdir(mode=0o700)
    for source in ("VERSION", "packages/fullstack/LICENSE", *PACKAGES):
        _copy(stage, source)
    _copy(stage, "docs/runtime.md", "README.md")
    for name in COMMON + (ADDITIONAL if mode == "full" else []):
        _copy(stage, f"coach/{name}.py")
    if mode == "lite":
        _copy(stage, "coach/local.py", "coach/__main__.py")
    else:
        _copy(stage, "coach/exercises.json")
        for file in ("handoff.md", "teaching-instructions.md"):
            _copy(stage, "packages/bridge/" + file)
        for f in APP:
            _copy(
                stage,
                "room/dist/CoachRoom.app/Contents/" + f,
                "CoachRoom.app/Contents/" + f,
            )
    for item in ASSETS:
        name = (
            item.split("/skill/")[-1]
            if item.startswith("packages/")
            else item.removeprefix("skill/")
        )
        _copy(stage, item, "skills/" + name)
        if item.endswith("scripts/check_progress.py"):
            _copy(stage, item)
    doc = dict(format=1, mode=mode, version=version, hashes=_files(stage))
    (stage / "release.json").write_text(
        json.dumps(doc, ensure_ascii=False, sort_keys=True)
    )
    name = version + "-" + mode
    validate(stage, name)
    return name


def install(home, mode, version=None):
    home = Path(home).resolve()
    releases = home / "releases"
    if releases.is_symlink():
        raise ValueError("unexpected release directory")
    releases.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=releases) as tmp:
        stage = Path(tmp).resolve() / "release"
        name = assemble(stage, mode, version)
        with lock(releases):
            if (releases / name).exists() or (releases / name).is_symlink():
                raise FileExistsError(name)
            stage.rename(releases / name)
    return activate(home, name)
