"""Daily local recovery point plus an optional classified private export."""

import json
import subprocess
import time
from datetime import date
from pathlib import Path

from packages.bridge.bridge import write_object

from . import backup, evidence, portable, recovery
from .archive import digest, load_checker, safe
from .workflow import lock


def policy(home):
    path = safe(home.resolve(), "private-backup.json")
    if not path.exists():
        return None
    doc = json.loads(path.read_bytes())
    if (
        doc["version"] != 1
        or type(doc["identity"]) is not int
        or not isinstance(doc["excluded"], list)
        or not all(isinstance(x, str) and x for x in doc["excluded"])
    ):
        raise ValueError("invalid backup enrollment")
    return doc


def enroll(home, workspace, repo, excluded, create=False, courses=None):
    """Bind the identity once. Replacing it needs manual reconciliation of any existing jobs."""
    workspace = Path(workspace).resolve()
    if (
        not workspace.is_dir()
        or type(create) is not bool
        or not isinstance(excluded, list)
        or not all(isinstance(x, str) and x.strip() for x in excluded)
    ):
        raise ValueError("workspace and local exclusions required")
    courses = [] if courses is None else courses
    portable.select(home, courses)
    courses = sorted(courses)
    with lock(home):
        existing = policy(home)
        if existing:
            if (
                existing["repo"] != repo
                or existing["workspace"] != str(workspace)
                or existing["excluded"] != excluded
                or existing.get("courses", []) != courses
            ):
                raise ValueError("different enrollment, review existing jobs first")
            backup.Github(repo, existing["identity"]).verify()
            return existing["identity"]
        remote = backup.Github(repo)
        identity = remote.create() if create else remote.verify()
        write_object(
            home / "private-backup.json",
            dict(
                version=1,
                repo=repo,
                identity=identity,
                workspace=str(workspace),
                excluded=excluded,
                courses=courses,
            ),
        )
        return identity


def destination(home, repo=None):
    doc = policy(home)
    if not doc or (repo is not None and doc["repo"] != repo):
        raise ValueError("no matching private repository")
    return backup.Github(doc["repo"], doc["identity"]), doc["excluded"]


def matching(record, remote):
    return (
        record.get("repo") == remote.repo
        and record.get("identity") == remote.identity
        and record.get("restored") is True
    )


def queue(home, snapshot, approved):
    return _queue(home, snapshot, approved, None)


def _queue(home, snapshot, approved, projection):
    remote, excluded = destination(home)
    data = backup.export(Path(snapshot), approved, excluded, projection=projection)
    backup.rehearse(data, excluded)
    key = digest(data) + ".json"
    with lock(home / "outbox"):
        verified = safe(home.resolve(), "verified/" + key)
        if verified.exists():
            record = json.loads(verified.read_bytes())
            if (
                matching(record, remote)
                and record["key"] == key
                and record.get("last_check") != "failed"
            ):
                return dict(status="unchanged", key=key)
        job = backup.enqueue(home / "outbox", data, remote.repo, remote.identity)
        return dict(status="queued", key=job.name)


def close_day(
    home,
    workspace,
    day,
    reference,
    summary,
    next_action,
    closed,
    practice=None,
    *,
    on_close=None,
):
    """Save the report marker and any new queue entry in the same offline recovery point."""
    if closed is not True:
        raise ValueError("daily closure needs an explicit end of day")
    when = date.fromisoformat(day)
    root = Path(workspace).resolve()
    vault = home.parent / (home.name + "-snapshots")
    name = when.isoformat() + "-" + digest(json.dumps([str(root), reference]).encode())
    point = vault / name
    report = dict(snapshot=str(point), remote="not_configured")

    def finish(source):
        enrolled = policy(home)
        if enrolled and enrolled["workspace"] != str(root):
            report["remote"] = "different_workspace"
        elif enrolled:
            hashes = json.loads((source / "manifest.json").read_bytes())["hashes"]
            ledgers = set(load_checker().FILES)
            approved = {
                name: v
                for name, v in hashes.items()
                if name in ledgers or backup.EVIDENCE.fullmatch(name)
            }
            try:
                selected = enrolled.get("courses", [])
                projection = portable.capture(source, selected) if selected else None
                if selected:
                    portable.select(home, selected)
                result = _queue(home, source, approved, projection)
            except (ValueError, OSError, KeyError, TypeError):
                report["remote"] = "review_required"
            else:
                report.update(remote=result["status"], key=result["key"])
        if on_close:
            report["weekly"] = on_close()

    with lock(vault):
        if point.exists():
            recovery.verify(point)
        marked = evidence.snapshot(root, day, reference, summary, next_action)
        report["closure"] = "saved" if marked else "already_saved"
        if not point.exists():
            report["counts"] = recovery.bundle(
                root,
                home,
                point,
                when,
                Path(practice) if practice else None,
                after_snapshot=finish,
            )
        else:
            source = point / "workspace"
            marker = "<!-- LCE-CLOSE " + digest(reference.encode()) + " -->"
            if marker not in (source / f"学习进度快照-{day}.md").read_text() or marked:
                raise ValueError("conflicting recovery point")
            report["counts"] = json.loads((source / "manifest.json").read_bytes())[
                "counts"
            ]
            finish(source)
    return report


def periodic(home, remote, excluded, now):
    """Rehearse the most recent verified snapshot weekly, with backoff on failure."""
    latest = None
    for path in (home / "verified").glob("*.json"):
        if not backup.KEY.fullmatch(path.name) or path.is_symlink():
            continue
        doc = json.loads(safe(home.resolve(), "verified/" + path.name).read_bytes())
        if (
            matching(doc, remote)
            and doc["key"] == path.name
            and (not latest or doc["at"] > latest["at"])
        ):
            latest = doc
    if latest is None or latest["next_check"] > now:
        return []
    key = latest["key"]
    try:
        data = remote.read(key)
        if digest(data) + ".json" != key:
            raise ValueError("wrong snapshot")
        counts = backup.rehearse(data, excluded)
        if counts != latest["counts"]:
            raise ValueError("ledger totals changed")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        latest.update(next_check=now + 3600, last_check="failed")
        write_object(home / "verified" / key, latest)
        return ["check_failed"]
    backup.receipt(home / "outbox", remote, key, now, counts)
    return ["restored"]


def process(home, repo=None, now=None):
    if not policy(home) and not (home / "outbox").is_dir():
        return []
    remote, excluded = destination(home, repo)
    now = time.time() if now is None else now
    with lock(home / "outbox"):

        def permit(state):
            selected = policy(home).get("courses", [])
            if [x["course"]["name"] for x in state["definitions"]] != selected:
                raise ValueError("course export selection changed")
            portable.select(home, selected)

        sent = backup.drain(home / "outbox", remote, now, excluded, permit=permit)
        return sent + periodic(home, remote, excluded, now)


def fetch(home, key, target):
    remote, excluded = destination(home)
    data = remote.read(key)
    if digest(data) + ".json" != key:
        raise ValueError("wrong snapshot")
    return backup.recover(data, Path(target), excluded)


def versions(home, key=None):
    remote, excluded = destination(home)
    if key is not None:
        data = remote.read(key)
        counts = backup.rehearse(data, excluded)
        payload = json.loads(data)
        return dict(
            key=key,
            restored=True,
            counts=counts,
            files=len(payload["files"]),
            courses=[
                d["course"]["name"]
                for d in payload.get("state", {}).get("definitions", [])
            ],
        )
    result = []
    for name in remote.keys():
        path = safe(home.resolve(), "verified/" + name)
        record = json.loads(path.read_bytes()) if path.exists() else {}
        at = (
            record["at"]
            if matching(record, remote) and record.get("key") == name
            else None
        )
        result.append(dict(key=name, last_local_check=at))
    return result
