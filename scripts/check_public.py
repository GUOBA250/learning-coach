"""Reject unexpected publication paths, personal profiles and secret-looking content."""

import json
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

ROOTS = {"coach", "tests", "packages", "scripts", "skill", "docs", "room"}
ROOT_FILES = {".gitignore", "README.md", "VERSION", "LICENSE", "CONTRIBUTING.md"}
ALLOWED_JSON = {
    "room/package.json",
    "room/package-lock.json",
    "packages/fullstack/package.json",
    "docs/course.example.json",
    "coach/exercises.json",
}
BLOCKED = {
    "node_modules",
    "dist",
    ".private",
    ".learning-coach-bridge",
    ".learning-coach-evidence",
    "__pycache__",
    ".git",
    ".learnings",
}
BAD = re.compile(
    r"/Users/[a-zA-Z0-9._-]+/|/home/[a-zA-Z0-9._-]+/|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[\w]{30,}|"
    r"sk-[A-Za-z0-9_-]{32,}|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|"
    r"(?i:https?://[^/\s:@]+:[^/\s@]+@)|\b1[3-9]\d{9}\b"
)


def private_markers():
    if not os.environ.get("COACH_PRIVATE_RULES"):
        return []
    rules = json.loads(Path(os.environ["COACH_PRIVATE_RULES"]).read_bytes())
    if not isinstance(rules, list) or not all(isinstance(s, str) and s for s in rules):
        raise ValueError("invalid private rules")
    return rules


def validate(name, raw, markers=()):
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or ".." in path.parts
        or str(path) != name
        or "\\" in name
    ):
        raise ValueError("invalid distribution path")
    if name not in ROOT_FILES and path.parts[0] not in ROOTS:
        raise ValueError(f"unclassified source: {name}")
    if (
        path.suffix
        not in {
            "",
            ".md",
            ".py",
            ".ts",
            ".js",
            ".swift",
            ".html",
            ".yaml",
            ".json",
            ".sh",
        }
        or path.suffix == ".json"
        and name not in ALLOWED_JSON
        or set(path.parts) & BLOCKED
        or any(
            part.startswith(".") and part not in {".gitignore", ".npmignore"}
            for part in path.parts
        )
    ):
        raise ValueError(name)
    if "profiles" in path.parts and path.name not in {
        "example.md",
        "TEMPLATE.md",
        ".gitignore",
    }:
        raise ValueError(name)
    if len(raw) > 1_500_000 or b"\0" in raw:
        raise ValueError(name)
    text = raw.decode("utf8")
    if BAD.search(text) or any(term in text or term in name for term in markers):
        raise ValueError(f"restricted content in {name}")


def git(*args, cwd=None):
    return subprocess.check_output(["git", *args], cwd=cwd)


def check_tree(revision="HEAD", cwd=None, seen=None):
    markers = private_markers()
    seen = seen if seen is not None else set()
    entries = git("ls-tree", "-rz", revision, cwd=cwd).decode().split("\0")
    for entry in filter(None, entries):
        meta, path = entry.split("\t", 1)
        mode, kind, oid = meta.split()
        if mode not in ("100644", "100755") or kind != "blob":
            raise ValueError(f"unexpected file mode: {path}")
        if (path, oid) not in seen:
            validate(path, git("cat-file", "blob", oid, cwd=cwd), markers)
            seen.add((path, oid))
    return len(entries) - 1


def check_workspace():
    markers = private_markers()
    names = (
        git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
        .decode()
        .split("\0")
    )
    for name in filter(None, names):
        path = Path(name)
        if path.is_symlink() or not path.is_file():
            raise ValueError(name)
        validate(name, path.read_bytes(), markers)
    staged = git("write-tree").decode().strip()
    check_tree(staged)
    return len(names) - 1


if __name__ == "__main__":
    print("source and index files checked", check_workspace())
