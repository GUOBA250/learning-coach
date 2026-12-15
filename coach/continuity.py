"""Reconstruct the last verified classroom boundary without access to the old account."""

import json
from datetime import datetime, timezone
from pathlib import Path

from packages.bridge.bridge import FINISH, PAUSE, BridgeError, user_text

from .session import prepare, prompt
from .workflow import lock


def _now():
    return datetime.now(timezone.utc).isoformat()


def cached(journal, state):
    thread = state["thread"]
    row = journal.db.execute(
        "select ids from segments where thread=? and opening=?",
        (thread, state["prompt"]),
    ).fetchone()
    if not row:
        return []
    ids = json.loads(row["ids"])
    if len(set(ids)) != len(ids):
        raise ValueError("repeated cached turn")
    turns = []
    for ident in ids:
        item = journal.db.execute(
            "select body from turns where thread=? and id=?", (thread, ident)
        ).fetchone()
        if not item:
            raise ValueError("incomplete cache")
        turns.append(dict(id=ident, status="completed", items=json.loads(item["body"])))
    if not turns or user_text(turns[-1]) != state["prompt"]:
        raise ValueError("opening changed")
    return turns


def handle_interruption(room, state):
    """A confirmed end that reached the journal before a crash is recoverable."""
    if state["status"] not in ("prepared", "dispatching", "delivered"):
        return state
    turns = cached(room.journal, state)
    state["status"] = "interrupted"
    state["interrupted_at"] = _now()
    state["last_confirmed"] = turns[0]["id"] if turns else None
    if turns and user_text(turns[0]).strip() in FINISH | PAUSE:
        try:
            result = room.reconcile(state, {"turns": turns})
        except (BridgeError, ValueError, TypeError, KeyError):
            state["review_required"] = True
        else:
            state["status"] = result["kind"]
            state["receipt"] = result
    return room.save(state)


def detach(room):
    with lock(room.home):
        # Retire all routes first. Repetition also repairs a crash after this barrier.
        room.journal.detach()
        changes = []
        for path in room.home.glob("*.json"):
            state = room.read(path.stem)
            if state["status"] in {"prepared", "dispatching", "delivered"}:
                next_state = handle_interruption(room, state)
                changes.append(dict(segment_id=path.stem, status=next_state["status"]))
        return dict(status="awaiting_binding", changed=changes)


def _successor(room, segment_id):
    for file in room.home.glob("*.json"):
        saved = room.read(file.stem)
        if saved.get("predecessor") == segment_id:
            return saved
    return None


def resume(
    room, segment_id, minutes, *, summary=None, materials=(), profile=(), criteria=()
):
    """Re-check the local item identities. Do not reuse the old address or unfiltered transcript."""
    with lock(room.home):
        state = room.read(segment_id)
        prior = state["task"]
        if state.get("successor") or _successor(room, segment_id):
            raise ValueError("continuation already exists")
        if state["status"] not in ("checkpoint", "interrupted") or state.get(
            "review_required"
        ):
            raise ValueError("resolve pending receipt before resuming")
        key = room.route_key(prior["subject"])
        thread = room.journal.route(key)
        if thread == state["thread"] and state["status"] == "interrupted":
            raise ValueError("new conversation required")
        room.ensure_free(thread)
        independent = prior["mode"] == "independent"
        if summary and (independent or len(summary) > 600):
            raise ValueError("invalid context")
        if "ledger" in state:
            from packages.bridge.bridge import load_checker, locate_rows

            current = locate_rows(
                Path(state["workspace"]),
                load_checker(),
                state["ledger"],
                list(state["rows"]),
            )
            if current != state["rows"]:
                raise ValueError("ledger changed")
        task = prepare(
            subject=prior["subject"],
            strategy=prior["strategy"],
            goal=prior["goal"],
            minutes=minutes,
            items=prior["items"],
            mode=prior["mode"],
            materials=materials,
            profile=profile,
            criteria=[*criteria, *(t["instruction"] for t in state.get("trials", []))],
            previous=prior,
            support=prior.get("support"),
        )
        task["policy"] = prior["policy"]
        task["continuity"] = {
            "saved": state["status"] == "checkpoint",
            "unconfirmed": state["status"] == "interrupted",
        }
        if not independent:
            if summary:
                task["continuity"]["verified_summary"] = summary
            if state.get("receipt"):
                task["continuity"]["progress"] = [
                    {k: item[k] for k in ("id", "outcome", "gap", "next_step")}
                    for item in state["receipt"]["items"]
                ]
        successor = {
            k: state[k]
            for k in (
                "workspace",
                "ledger",
                "rows",
                "local_record",
                "review_refs",
                "trials",
            )
            if k in state
        }
        successor.update(
            status="prepared",
            thread=thread,
            route_key=key,
            task=task,
            prompt=prompt(task),
            predecessor=segment_id,
        )
        room.save(successor)
        room.save(dict(state, successor=task["segment_id"]))
        return successor


def pending(room):
    """Return only actionable identifiers. No automatic dispatch."""
    result = []
    for path in sorted(room.home.glob("*.json")):
        state = room.read(path.stem)
        task = state["task"]
        if state.get("successor") or state["status"] == "cancelled":
            continue
        gaps = [
            row["id"]
            for row in state.get("receipt", {}).get("items", [])
            if row["outcome"] in {"not_started", "unresolved"}
        ]
        if state["status"] == "imported" and not gaps:
            continue
        try:
            active = (
                room.journal.route(room.route_key(task["subject"])) == state["thread"]
            )
        except ValueError:
            active = False
        result.append(
            dict(
                segment_id=path.stem,
                task_id=task["task_id"],
                subject=task["subject"],
                status=state["status"],
                remaining=gaps,
                active=active,
            )
        )
    return result


def dispatch(room, segment_id):
    """Claim once before host send. A timeout is ambiguous and requires readback."""
    with lock(room.home):
        state = room.read(segment_id)
        if state["status"] != "prepared":
            raise ValueError("already claimed, read back before retry")
        if (
            room.journal.route(room.route_key(state["task"]["subject"]))
            != state["thread"]
        ):
            raise ValueError("retired target")
        state.update(status="dispatching", claimed_at=_now())
        room.save(state)
        return dict(threadId=state["thread"], prompt=state["prompt"])


def cancel(room, segment_id, reason):
    with lock(room.home):
        state = room.read(segment_id)
        if (
            not reason.strip()
            or state["status"] in {"finish", "imported"}
            or state.get("successor")
        ):
            raise ValueError("cannot cancel without review")
        state.update(status="cancelled", reason=reason, closed_at=_now())
        room.save(state)
        return state["status"]
