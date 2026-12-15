"""Read-only workspace deltas and a verified external rehearsal. Never replace live records."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from packages.bridge.bridge import PAUSED_PHASES, Bridge, load_checker, write_object

from . import archive, bootstrap, evidence, install, recovery
from .archive import digest, safe


def _identity(value):
    return digest(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    )


def _data(root, day):
    files, counts = archive.inventory(root, day)
    hashes = {name: digest(safe(root, name).read_bytes()) for name in files}
    return dict(hashes=hashes, counts=counts)


def _state(home, practice):
    home = Path(home).resolve()
    selected = [
        "private-backup.json",
        *recovery.PROFILES,
        *(name + "/*.json" for name in (*recovery.STATE, *recovery.INACTIVE)),
    ]
    result = {}
    for root, patterns, label in [
        (home, selected, "home"),
        (practice, recovery.PRACTICE, "practice"),
    ]:
        if root is None:
            continue
        if root.is_symlink() or label == "practice" and not root.is_dir():
            raise ValueError("invalid migration data root")
        root = root.resolve()
        result[label] = {}
        for pattern in patterns:
            for path in sorted(root.glob(pattern)):
                name = str(path.relative_to(root))
                result[label][name] = digest(safe(root, name).read_bytes())
    journal = safe(home, "journal.sqlite")
    if journal.exists():
        # Hash logical data, including uncheckpointed WAL rows. Raw DB headers may change on copy.
        checksum = hashlib.sha256()
        with closing(sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("begin")
            result["schema"] = db.execute("pragma user_version").fetchone()[0]
            for part in db.iterdump():
                checksum.update(part.encode() + b"\0")
        result["journal"] = checksum.hexdigest()
    active = home / "current"
    if active.is_symlink() or active.exists():
        target = active.resolve(strict=True)
        if not active.is_symlink() or target.parent != home / "releases":
            raise ValueError("unknown installation layout")
        result["runtime"] = _identity(install.validate(target, target.name))
    return _identity(result)


def _check_legacy(root):
    legacy = Bridge(root)
    if (
        legacy.local.is_symlink()
        or legacy.state.is_symlink()
        or legacy.config.is_symlink()
    ):
        raise ValueError("unexpected legacy link")
    task = legacy.current()
    config = legacy.binding()
    if config.get("schema_version", 1) != 1:
        raise ValueError("unknown legacy configuration")
    phase = task.get("phase", "idle")
    active = {*PAUSED_PHASES, "teaching"}
    parked = task.get("parked", {})
    return dict(
        phase=phase,
        open=phase in active or any(x.get("phase") in active for x in parked.values()),
        parked=len(parked),
        pending=len(task.get("pending", [])),
        account=config.get(
            "account_state", "bound" if config.get("conversation_id") else "unbound"
        ),
        retired=len(config.get("retired_conversations", [])),
    )


def _rows(folder):
    checker = load_checker()
    return {
        (name, r["ID"]): r
        for name in checker.FILES
        for r in checker.read_table(safe(folder, name))
    }


def _barriers(root, rows):
    reasons = []
    if any(
        json.loads(f.read_bytes()).get("status") != "committed"
        for f in (root / evidence.FOLDER).glob("*.json")
    ):
        reasons.append("incomplete_answer")
    for doc in evidence.events(root):
        item = doc["event"]
        row = rows.get((item["ledger"], item["id"]))
        if not row or doc["marker"] not in row["依据"]:
            raise ValueError("lost evidence pointer")
    return reasons


def compare(workspace, baseline, day):
    when = date.fromisoformat(day)
    root = Path(workspace)
    old = Path(baseline)
    if root.is_symlink() or old.is_symlink():
        raise ValueError("expected original source and snapshot directories")
    root = root.resolve()
    old = old.resolve()
    if old.is_relative_to(root) or root.is_relative_to(old):
        raise ValueError("separate baseline required")
    with TemporaryDirectory() as tmp:
        prior = Path(tmp).resolve() / "old"
        current = Path(tmp).resolve() / "new"
        archive.restore(old, prior)
        archive.snapshot(root, current, when)
        prior_day = date.fromisoformat(
            json.loads((old / archive.MANIFEST).read_bytes())["date"]
        )
        if prior_day > when:
            raise ValueError("baseline is newer than the requested audit")
        before = _data(prior, prior_day)
        after = _data(current, when)
        rows = _rows(current)
        old_rows = _rows(prior)
        previous = before["hashes"]
        latest = after["hashes"]
        files = dict(
            added=sorted(latest.keys() - previous.keys()),
            removed=sorted(previous.keys() - latest.keys()),
            changed=sorted(
                k for k in previous.keys() & latest.keys() if previous[k] != latest[k]
            ),
        )

        def items(keys):
            return [dict(ledger=k[0], id=k[1]) for k in sorted(keys)]

        records = dict(
            added=items(rows.keys() - old_rows.keys()),
            removed=items(old_rows.keys() - rows.keys()),
            changed=[],
        )
        for key in sorted(old_rows.keys() & rows.keys()):
            changed = [k for k in old_rows[key] if old_rows[key][k] != rows[key][k]]
            if changed:
                records["changed"].append(
                    dict(ledger=key[0], id=key[1], fields=changed)
                )
        barriers = _barriers(current, rows)
        if records["removed"] or files["removed"]:
            barriers.append("missing_records_or_files")
        legacy = _check_legacy(current)
        if legacy["open"]:
            barriers.append("unfinished_legacy_lesson")
        check = bootstrap.audit(current, when)
        if _data(root, when) != after:
            raise ValueError("source changed during inspection")
        receipt = dict(before=_identity(before), after=_identity(after), day=day)
        return dict(
            **receipt,
            token=_identity(receipt),
            files=files,
            records=records,
            counts=after["counts"],
            inventory=len(latest),
            legacy=legacy,
            latest=check["latest"],
            due=len(check["due"]),
            algorithm_queue=len(check["algorithm_queue"]),
            warnings=check["coverage_warnings"],
            barriers=barriers,
        )


def prepare(home, workspace, baseline, day, expected, target, practice=None):
    """Seal a reviewed inventory and prove that it restores to an unbound directory."""
    output = Path(target)
    root = Path(workspace).resolve()
    if Path(baseline).is_symlink():
        raise ValueError("unexpected baseline link")
    baseline = Path(baseline).resolve()
    home = Path(home).resolve()
    practice = Path(practice) if practice else None
    if (
        output.exists()
        or output.is_symlink()
        or any(
            output.resolve().is_relative_to(p)
            for p in (root, baseline, home, *([practice.resolve()] if practice else []))
        )
    ):
        raise ValueError("use a separate new rehearsal directory")
    report = compare(workspace, baseline, day)
    if report["token"] != expected or report["barriers"]:
        raise ValueError("source changed or unresolved migration items")
    output = output.resolve()
    state = _state(home, practice)
    output.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    when = date.fromisoformat(day)
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp).resolve() / "check"
        stage.mkdir(mode=0o700)
        snapshot = stage / "bundle"
        restored = stage / "trial"
        counts = recovery.bundle(root, home, snapshot, when, practice)
        if (
            counts != report["counts"]
            or _identity(_data(snapshot / "workspace", when)) != report["after"]
        ):
            raise ValueError("data changed before backup")
        if recovery.recover(snapshot, restored) != counts:
            raise ValueError("restored counts differ")
        raw = _data(snapshot / "workspace", when)
        trial = _data(restored / "workspace", when)
        difference = sorted(
            n
            for n in set(raw["hashes"]) | set(trial["hashes"])
            if raw["hashes"].get(n) != trial["hashes"].get(n)
        )
        if set(difference) - {
            archive.BRIDGE + "/config.json",
            archive.BRIDGE + "/state.json",
        }:
            raise ValueError("unexpected changes in restored data")
        if Bridge(restored / "workspace").binding().get("conversation_id"):
            raise ValueError("legacy binding survived restore")
        if (
            _identity(_data(root, when)) != report["after"]
            or _state(home, practice) != state
        ):
            raise ValueError("new records arrived, repeat the rehearsal")
        result = dict(
            version=1,
            status="rehearsed",
            workspace=report["after"],
            day=day,
            counts=counts,
            normalized=difference,
            token=expected,
            manifest=digest((snapshot / "bundle.json").read_bytes()),
            state=state,
            has_practice=practice is not None,
            report_hash=_identity(report),
        )
        write_object(stage / "changes.json", report)
        write_object(stage / "receipt.json", result)
        # Recovered lessons must point at the final location, even after staging is renamed.
        for f in (restored / "state/lessons").glob("*.json"):
            doc = json.loads(f.read_bytes())
            if "workspace" in doc:
                doc["workspace"] = str(output / "trial/workspace")
                write_object(f, doc)
        stage.rename(output)
    return result


def check(home, workspace, rehearsal, expected, practice=None):
    """Compare again immediately before switching the host entry, while writers are stopped."""
    path = Path(rehearsal)
    if path.is_symlink() or Path(workspace).is_symlink():
        raise ValueError("unexpected migration link")
    path = path.resolve()
    receipt = json.loads(safe(path, "receipt.json").read_bytes())
    changes = json.loads(safe(path, "changes.json").read_bytes())
    snapshot = safe(path, "bundle")
    recovery.verify(snapshot)
    day = date.fromisoformat(receipt["day"])
    source = _identity(_data(snapshot / "workspace", day))
    if (
        receipt.get("version") != 1
        or receipt.get("status") != "rehearsed"
        or receipt["token"] != expected
        or changes["token"] != expected
        or changes["barriers"]
        or receipt["workspace"] != source
        or receipt["report_hash"] != _identity(changes)
        or receipt["counts"] != changes["counts"]
        or receipt["day"] != changes["day"]
        or changes["after"] != source
        or _identity({k: changes[k] for k in ("before", "after", "day")}) != expected
        or receipt["manifest"] != digest((snapshot / "bundle.json").read_bytes())
    ):
        raise ValueError("invalid rehearsal receipt")
    if _identity(_data(Path(workspace).resolve(), day)) != source:
        raise ValueError("source changed, capture the latest delta")
    if receipt["has_practice"] != (practice is not None) or receipt["state"] != _state(
        home, Path(practice) if practice else None
    ):
        raise ValueError("course data or runtime changed, repeat the rehearsal")
    return dict(status="workspace_unchanged", counts=receipt["counts"], token=expected)
