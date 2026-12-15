"""Reversible, lesson-scoped experiments. Observe only later independent evidence."""

import json
from datetime import date
from pathlib import Path

from .archive import safe
from .evidence import checked_history, events
from .retrospective import classify, signals


def trials_for(workspace, ledger, refs):
    root = Path(workspace).resolve()
    docs = sorted(
        (
            d
            for d in events(root)
            if d["event"]["ledger"] == ledger and d["event"]["id"] in refs
        ),
        key=lambda d: (d["event"]["day"], d["created"]),
    )
    trials = []
    for suggestion in signals(docs):
        key = suggestion["id"]
        if refs[key] != suggestion["sources"][-1]:
            continue
        baseline = [
            d["marker"]
            for d in docs
            if d["event"]["reference"] in suggestion["sources"]
        ]
        trials.append(
            dict(
                **suggestion,
                baseline=baseline,
                instruction=f"第 {key} 项已有同一缺口的重复记录。这一次先改用另一组具体数据，补所需前置，再撤掉提示回原题。保留仍不懂的步骤。",
                rollback="仅本次补讲试用，本段结束后不保留为偏好。未改善时交还教练另选方式。",
            )
        )
    return trials


def _result(state, trial, docs, rows):
    ledger, key = trial["ledger"], trial["id"]
    row = rows[ledger, key]
    base = dict(
        id=key,
        ledger=ledger,
        sources=trial["sources"],
        measure=trial["measure"],
        segment=state["task"]["segment_id"],
        rollback=trial["rollback"],
        outcome="pending",
    )
    if not all(marker in row["依据"] for marker in trial["baseline"]):
        raise ValueError("review trial baseline is missing")
    if state["status"] == "cancelled":
        return dict(base, outcome="withdrawn")
    if state["status"] != "imported":
        return dict(base, outcome="awaiting_import")
    receipt = next(r for r in state["receipt"]["items"] if r["id"] == key)
    if receipt["outcome"] not in {"explained", "assisted_pass"}:
        return dict(base, outcome="unconfirmed")
    day = state["study_day"]
    if f"LCB:{state['task']['task_id']}" not in row["依据"]:
        raise ValueError("review not confirmed in current ledger")
    for doc in docs:
        event = doc["event"]
        if (
            event["ledger"] != ledger
            or event["id"] != key
            or event["phase"] != "independent"
            or event["day"] <= day
            or doc["created"] < state["imported_at"]
        ):
            continue
        if doc["marker"] not in row["依据"]:
            raise ValueError("missing follow-up evidence")
        result = classify(doc)
        if result == "未证实独立通过":
            continue
        return dict(
            base,
            outcome="passed"
            if result == "独立通过" and not doc["pending"]
            else "needs_review",
            observed=event["day"],
            reference=event["reference"],
        )
    return base


def monitor(home, workspace, day):
    end = date.fromisoformat(day)
    root = Path(workspace).resolve()
    history, rows = checked_history(root)
    docs = [d for d in history if date.fromisoformat(d["event"]["day"]) <= end]
    attempts = []
    stalls = []
    for path in sorted((home / "lessons").glob("*.json")):
        state = json.loads(
            safe(home.resolve(), str(path.relative_to(home))).read_bytes()
        )
        if (
            state.get("successor")
            or (state.get("workspace") and Path(state["workspace"]).resolve() != root)
            or state.get("study_day", day) > day
        ):
            continue
        attempts.extend(
            _result(state, trial, docs, rows) for trial in state.get("trials", [])
        )
        for obs in state.get("observations", []):
            if obs["decision"]["action"] == "handoff_gap":
                stalls.append(
                    dict(
                        item=obs["item"],
                        turn=obs["turn_id"],
                        segment=state["task"]["segment_id"],
                        gap=obs["gap"],
                    )
                )
    failures = []
    for path in (home / "outbox").glob("*.json"):
        job = json.loads(safe(home.resolve(), str(path.relative_to(home))).read_bytes())
        if job.get("attempts", 0) >= 2:
            failures.append(
                dict(type="backup_retry", id=path.stem, count=job["attempts"])
            )
    for path in (home / "verified").glob("*.json"):
        doc = json.loads(safe(home.resolve(), str(path.relative_to(home))).read_bytes())
        if doc.get("last_check") == "failed":
            failures.append(dict(type="restore_failed", id=path.stem))
    return dict(
        trials=attempts,
        stalled=stalls,
        operations=failures,
        note="后续独立表现只作观察，不据此认定因果或更改本人规则。",
    )
