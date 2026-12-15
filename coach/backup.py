"""A content-addressed outbox for a single private, user-owned destination."""

import base64
import json
import re
import subprocess
import tempfile
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote

from packages.bridge.bridge import write_object

from .archive import digest, load_checker, safe

KEY = re.compile(r"[0-9a-f]{64}\.json")
RESTRICTED = re.compile(
    r"-----BEGIN [ A-Z]*PRIVATE KEY|gh[pousr]_[a-zA-Z0-9]{30,}|github_pat_[\w]{30,}|"
    r"sk-[a-zA-Z0-9_-]{24,}|://[^/\s:@]+:[^/\s@]+@|(?i:authorization\s*:\s*bearer\s+\S+)|"
    r"(?i:(?:password|api[_-]?key|access[_-]?token)\s*[=:]\s*[\"']?[\w./+=-]{16,})"
)
EVIDENCE = re.compile(r"\.learning-coach-evidence/[0-9a-f]{64}\.json")
CHECK_INTERVAL = 7 * 86400


def validate_name(name, allowed):
    if name not in allowed and not (
        re.fullmatch(r"学习配置/[\w-]+\.md|手写/[\w. -]+\.js", name)
        or EVIDENCE.fullmatch(name)
    ):
        raise ValueError("not exportable")


def inspect_file(name, raw, excluded=()):
    text = raw.decode("utf-8")
    if (
        "\x00" in text
        or RESTRICTED.search(text)
        or any(term in text or term in name for term in excluded)
    ):
        raise ValueError("sensitive or local-only material")
    if EVIDENCE.fullmatch(name):
        from .evidence import _hash

        doc = json.loads(text)
        decoded = json.dumps(doc, ensure_ascii=False)
        if RESTRICTED.search(decoded) or any(term in decoded for term in excluded):
            raise ValueError("sensitive encoded answer")
        e = doc["event"]
        if (
            doc["status"] != "committed"
            or doc["marker"] != "LCE:" + _hash(e)
            or e["ledger"] not in load_checker().FILES
            or Path(name).stem != digest(e["reference"].encode())
        ):
            raise ValueError("unverified answer")


def _check_projection(state, excluded):
    data = json.dumps(
        state, sort_keys=True, ensure_ascii=False, allow_nan=False
    ).encode()
    inspect_file("course-state", data, excluded)
    return digest(data)


def export(snapshot, approved, excluded=(), *, projection=None):
    snapshot = snapshot.resolve()
    manifest = snapshot / "manifest.json"
    if manifest.is_symlink():
        raise ValueError("unsafe manifest")
    hashes = json.loads(manifest.read_bytes())["hashes"]
    allowed = set(load_checker().FILES)
    result = {}
    for name, expected in approved.items():
        validate_name(name, allowed)
        raw = safe(snapshot, name).read_bytes()
        if digest(raw) != expected or hashes.get(name) != expected:
            raise ValueError("approval stale")
        inspect_file(name, raw, excluded)
        result[name] = base64.b64encode(raw).decode()
    if not result:
        raise ValueError("nothing approved")
    doc = {"version": 1, "files": result, "hashes": approved}
    if projection is not None:
        doc.update(
            version=2,
            state=projection,
            state_hash=_check_projection(projection, excluded),
        )
    return json.dumps(doc, sort_keys=True).encode()


def recover(payload, target, excluded=()):
    doc = json.loads(payload)
    members = {"version", "files", "hashes"}
    if doc.get("version") == 2:
        members.update(("state", "state_hash"))
        if _check_projection(doc["state"], excluded) != doc["state_hash"]:
            raise ValueError("invalid private course data")
    if (
        set(doc) != members
        or type(doc["version"]) is not int
        or doc["version"] not in (1, 2)
        or not doc["files"]
        or set(doc["files"]) != set(doc["hashes"])
        or target.exists()
        or target.is_symlink()
    ):
        raise ValueError("unexpected backup")
    checker = load_checker()
    allowed = set(checker.FILES)
    ledgers = allowed.intersection(doc["files"])
    if ledgers and ledgers != allowed:
        raise ValueError("incomplete ledger set")
    counts = {}
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        stage = Path(folder).resolve() / "data"
        stage.mkdir(mode=0o700)
        for name, encoded in doc["files"].items():
            validate_name(name, allowed)
            raw = base64.b64decode(encoded, validate=True)
            if digest(raw) != doc["hashes"][name]:
                raise ValueError("damaged backup")
            inspect_file(name, raw, excluded)
            out = safe(stage, name)
            out.parent.mkdir(parents=True, exist_ok=True)
            if out.exists():
                raise ValueError("colliding file name")
            out.write_bytes(raw)
        if ledgers:
            if checker.audit(stage, date.today())["errors"]:
                raise ValueError("restored ledger audit failed")
            rows = {
                (ledger, row["ID"]): row
                for ledger in ledgers
                for row in checker.read_table(stage / ledger)
            }
            counts = {
                ledger: sum(1 for k in rows if k[0] == ledger) for ledger in ledgers
            }
            for path in (stage / ".learning-coach-evidence").glob("*.json"):
                event = json.loads(path.read_bytes())
                e = event["event"]
                if event["marker"] not in rows[e["ledger"], e["id"]]["依据"]:
                    raise ValueError("restored evidence not linked")
        elif any(EVIDENCE.fullmatch(n) for n in doc["files"]):
            raise ValueError("answers require ledger context")
        if doc["version"] == 2:
            from . import portable

            if ledgers != allowed:
                raise ValueError("course restoration requires all ledgers")
            portable.rebuild(stage, doc["state"])
        stage.rename(target)
    return counts


def rehearse(payload, excluded=()):
    with tempfile.TemporaryDirectory() as folder:
        return recover(payload, Path(folder) / "restore", excluded)


class Github:
    """Use the authenticated GitHub CLI without copying its credentials."""

    def __init__(self, repo, identity=None):
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_-]+", repo):
            raise ValueError("expected owner/repository")
        self.repo = repo
        self.identity = identity

    def call(self, *args, body=None):
        return subprocess.run(
            ["gh", "api", "--hostname", "github.com", *args],
            input=body,
            capture_output=True,
            timeout=60,
            check=True,
        ).stdout

    def verify(self):
        info = json.loads(self.call("repos/" + self.repo))
        owner = json.loads(self.call("user"))["login"]
        if (
            info.get("private") is not True
            or info.get("visibility") != "private"
            or info["full_name"] != self.repo
            or info["owner"]["login"] != owner
            or info.get("fork") is not False
            or info.get("archived") is not False
            or type(info.get("id")) is not int
            or self.identity is not None
            and self.identity != info["id"]
        ):
            raise ValueError("private ownership not verified")
        self.identity = info["id"]
        self.branch = info.get("default_branch")
        return self.identity

    def create(self):
        owner, name = self.repo.split("/")
        if json.loads(self.call("user"))["login"] != owner:
            raise ValueError("wrong account")
        body = json.dumps(dict(name=name, private=True, auto_init=True)).encode()
        self.call("-X", "POST", "user/repos", "--input", "-", body=body)
        return self.verify()

    def read(self, key):
        if not KEY.fullmatch(key):
            raise ValueError("invalid backup key")
        self.verify()
        raw = self.call(
            "repos/" + self.repo + "/contents/" + key,
            "-H",
            "Accept: application/vnd.github.raw+json",
        )
        if digest(raw) + ".json" != key:
            raise ValueError("remote verification failed")
        return raw

    def keys(self):
        self.verify()
        path = "repos/" + self.repo
        items = json.loads(self.call(path + "/contents"))
        if not isinstance(items, list):
            raise ValueError("expected private snapshot listing")
        if len(items) >= 1000:
            if not self.branch:
                raise ValueError("verify the backup branch")
            tree = json.loads(
                self.call(
                    path + "/git/trees/" + quote(self.branch, safe="") + "?recursive=1"
                )
            )
            if tree.get("truncated") is not False:
                raise ValueError("incomplete backup listing")
            return sorted(
                {
                    e["path"]
                    for e in tree["tree"]
                    if e.get("type") == "blob" and KEY.fullmatch(e["path"])
                }
            )
        return sorted(
            {
                e["name"]
                for e in items
                if e.get("type", "file") == "file" and KEY.fullmatch(e["name"])
            }
        )

    def sync(self, data):
        rehearse(data)
        key = digest(data) + ".json"
        path = "repos/" + self.repo + "/contents"
        if key not in self.keys():
            body = json.dumps(
                {
                    "message": "Save coach snapshot",
                    "content": base64.b64encode(data).decode(),
                }
            ).encode()
            self.verify()
            self.call("-X", "PUT", path + "/" + key, "--input", "-", body=body)
        remote = self.read(key)
        if remote != data:
            raise ValueError("remote verification failed")
        rehearse(remote)
        return key


def stamp(now):
    return datetime.fromtimestamp(now, timezone.utc).isoformat()


def receipt(queue, remote, key, now, counts):
    folder = queue.parent / "verified"
    if folder.is_symlink():
        raise ValueError("unsafe verification path")
    folder.mkdir(mode=0o700, exist_ok=True)
    write_object(
        folder / key,
        dict(
            key=key,
            repo=remote.repo,
            identity=remote.identity,
            at=stamp(now),
            restored=True,
            counts=counts,
            next_check=now + CHECK_INTERVAL,
        ),
    )


def enqueue(queue, data, repo, identity):
    if type(identity) is not int or identity < 1 or queue.is_symlink():
        raise ValueError("enroll a private destination before queueing")
    Github(repo, identity)
    queue.mkdir(mode=0o700, parents=True, exist_ok=True)
    job = queue / (digest(data) + ".json")
    if job.is_symlink():
        raise ValueError("unsafe job path")
    if not job.exists():
        write_object(
            job,
            {
                "repo": repo,
                "identity": identity,
                "attempts": 0,
                "retry": 0,
                "body": base64.b64encode(data).decode(),
            },
        )
    else:
        entry = json.loads(job.read_bytes())
        if (
            entry.get("repo") != repo
            or entry.get("identity") != identity
            or base64.b64decode(entry["body"], validate=True) != data
        ):
            raise ValueError("different job already queued")
    return job


def drain(queue, remote, now=None, excluded=(), *, permit=None):
    now = time.time() if now is None else now
    results = []
    if queue.is_symlink():
        raise ValueError("unsafe outbox")
    for job in sorted(queue.glob("*.json")):
        if job.is_symlink() or not KEY.fullmatch(job.name):
            results.append("blocked")
            continue
        try:
            entry = json.loads(job.read_bytes())
            if entry["repo"] != remote.repo or entry["identity"] != remote.identity:
                raise ValueError("wrong destination")
            if entry["retry"] > now:
                continue
            data = base64.b64decode(entry["body"], validate=True)
            if digest(data) != job.stem or type(entry["attempts"]) is not int:
                raise ValueError("job changed")
            counts = rehearse(data, excluded)
            doc = json.loads(data)
            if "state" in doc:
                if not permit:
                    raise ValueError("verify the selected courses before sending")
                permit(doc["state"])
        except (ValueError, TypeError, KeyError, OSError):
            results.append("blocked")
            continue
        try:
            key = remote.sync(data)
            if key != job.name:
                raise ValueError("unverified remote key")
            receipt(queue, remote, key, now, counts)
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            entry["attempts"] += 1
            entry["retry"] = now + min(3600, 30 * 2 ** min(7, entry["attempts"] - 1))
            entry["error"] = type(error).__name__
            write_object(job, entry)
            results.append("pending")
        else:
            job.unlink()
            results.append(key)
    return results
