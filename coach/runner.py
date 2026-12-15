"""Optional event-driven private backup. One short-lived process, no login or calendar job."""

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from packages.bridge.bridge import write_object

from . import backup, install, vault
from .archive import safe
from .common import lock


def _executable(file):
    path = Path(file)
    if (
        not path.is_absolute()
        or path.resolve() != path
        or path.name != "gh"
        or not os.access(path, os.X_OK)
    ):
        raise ValueError("verify GitHub CLI installation")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _release(home):
    active = home / "current"
    path = active.resolve(strict=True)
    if (
        not active.is_symlink()
        or path.parent != home / "releases"
        or install.validate(path, path.name)["mode"] != "full"
    ):
        raise ValueError("full installation required for background sync")
    return path


def configure(home, repo, enabled):
    """Explicit opt in. Disabling works offline and never discards the queue."""
    if type(enabled) is not bool:
        raise ValueError("choose enabled or disabled")
    home = home.resolve()
    with lock(home):
        target, _ = vault.destination(home, repo)
        enrollment = vault.policy(home)
        if enabled:
            _release(home)
            found = shutil.which("gh")
            if not found:
                raise ValueError("install and authenticate GitHub CLI first")
            path = Path(found).resolve()
            signature = _executable(path)
            target.verify()
            enrollment["on_use"] = dict(executable=str(path), sha256=signature)
        else:
            enrollment.pop("on_use", None)
        write_object(safe(home, "private-backup.json"), enrollment)
    return dict(enabled=enabled, repo=repo)


def _guard(home):
    stream = safe(home, "backup-worker.lock").open("a")
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        raise
    return stream


def status(home, now=None):
    """Inspect job summaries locally without touching the network or exposing answer content."""
    home = home.resolve()
    policy = vault.policy(home)
    if not policy:
        return dict(enrolled=False, enabled=False)
    now = time.time() if now is None else now
    remote, _ = vault.destination(home)
    ready = waiting = blocked = 0
    earliest = None
    latest = None
    for folder in ("verified", "outbox"):
        for file in sorted(safe(home, folder).glob("*.json")):
            if file.is_symlink() or not backup.KEY.fullmatch(file.name):
                blocked += 1
                continue
            try:
                doc = json.loads(file.read_bytes())
                if doc["repo"] != remote.repo or doc["identity"] != remote.identity:
                    raise ValueError("unrelated file")
                if folder == "verified":
                    if (
                        not vault.matching(doc, remote)
                        or doc["key"] != file.name
                        or not isinstance(doc["at"], str)
                        or not isinstance(doc["next_check"], (int, float))
                    ):
                        raise ValueError("invalid receipt")
                    if latest is None or doc["at"] > latest["at"]:
                        latest = doc
                else:
                    if doc["retry"] <= now:
                        ready += 1
                    else:
                        waiting += 1
                        earliest = min(earliest or doc["retry"], doc["retry"])
            except (FileNotFoundError,):
                # A concurrent worker may just have retired an item.
                continue
            except (OSError, KeyError, TypeError, ValueError):
                blocked += 1
    busy = False
    try:
        _guard(home).close()
    except BlockingIOError:
        busy = True
    return dict(
        enrolled=True,
        enabled=bool(policy.get("on_use")),
        busy=busy,
        ready=ready,
        waiting=waiting,
        blocked=blocked,
        retry_at=earliest,
        verify_due=latest is not None and latest["next_check"] <= now,
        last_verified=latest["at"] if latest else None,
        last_result=latest.get("last_check", "verified") if latest else None,
        key=latest["key"] if latest else None,
    )


def after(home, workspace):
    """Never let a network failure or a changed executable prevent local study."""
    home = home.resolve()
    try:
        policy = vault.policy(home)
        if not policy or not policy.get("on_use"):
            return None
        if Path(workspace).resolve() != Path(policy["workspace"]).resolve():
            return "different_workspace"
        report = status(home)
        if report["busy"]:
            return "working"
        if not report["ready"] and not report["verify_due"]:
            if report["blocked"]:
                return "review_required"
            return "waiting" if report["waiting"] else "idle"
        config = policy["on_use"]
        gh = Path(config["executable"])
        if _executable(gh) != config["sha256"]:
            raise ValueError("GitHub CLI has changed")
        release = _release(home)
        env = {
            k: os.environ[k]
            for k in (
                "HOME",
                "USER",
                "TMPDIR",
                "LANG",
                "GH_CONFIG_DIR",
                "XDG_CONFIG_HOME",
            )
            if k in os.environ
        }
        env.update(PATH=str(gh.parent) + ":/usr/bin:/bin", GH_PROMPT_DISABLED="1")
        subprocess.Popen(
            [
                sys.executable,
                "-E",
                "-s",
                "-B",
                "-m",
                "coach.runner",
                str(home),
                policy["repo"],
            ],
            cwd=release,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
        return "started"
    except (OSError, TypeError, KeyError, ValueError, subprocess.SubprocessError):
        return "review_required"


def once(home, repo):
    home = home.resolve()
    try:
        guard = _guard(home)
    except BlockingIOError:
        return []
    with guard:
        enrollment = vault.policy(home)
        if not enrollment or not enrollment.get("on_use") or enrollment["repo"] != repo:
            return []
        config = enrollment["on_use"]
        if (
            shutil.which("gh") != config["executable"]
            or _executable(config["executable"]) != config["sha256"]
            or _release(home) != Path(__file__).resolve().parents[1]
        ):
            raise ValueError("private backup installation changed")
        return vault.process(home, repo)


if __name__ == "__main__":
    once(Path(sys.argv[1]), sys.argv[2])
