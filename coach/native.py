"""Host-facing read contract. The native client remains the only network transport."""

from pathlib import Path

from packages.bridge.bridge import Bridge, user_text, uuid_text

from .continuity import cached
from .workflow import lock


def migrate_routes(room, workspace, subject, *, page=None):
    """Import revoked v1 IDs. An existing binding needs a matching native page."""
    legacy = Bridge(Path(workspace))
    if legacy.local.is_symlink() or legacy.config.is_symlink():
        raise ValueError("invalid legacy location")
    binding = legacy.binding()
    if binding.get("schema_version", 1) != 1:
        raise ValueError("unknown legacy version")
    retired = {uuid_text(k) for k in binding.get("retired_conversations", [])}
    target = binding.get("conversation_id")
    if target:
        target = uuid_text(target)
    if page is not None and (
        not target
        or target in retired
        or binding.get("account_state", "ready") != "ready"
        or page["thread"]["kind"] != "chatgpt"
        or page["thread"]["id"] != target
    ):
        raise ValueError("legacy thread mismatch")
    key = room.route_key(subject)
    with lock(room.home), room.journal.db as db:
        db.execute("begin immediate")
        for thread in retired:
            existing = db.execute(
                "select active from routes where thread=?", (thread,)
            ).fetchone()
            if existing and existing[0]:
                raise ValueError("active route was retired in legacy records")
            db.execute("insert or ignore into routes values(?,?,0)", (thread, key))
        if page is not None:
            existing = db.execute(
                "select subject,active from routes where thread=?", (target,)
            ).fetchone()
            if existing and (not existing[1] or existing[0] != key):
                raise ValueError("retired or reassigned target")
            if not existing:
                if db.execute(
                    "select 1 from routes where subject=? and active=1", (key,)
                ).fetchone():
                    raise ValueError("already bound")
                db.execute("insert into routes values(?,?,1)", (target, key))
    return dict(
        imported_retired=len(retired),
        binding="verified"
        if page is not None
        else "unverified"
        if target
        else "awaiting_binding",
    )


def read_request(room, segment_id):
    state = room.read(segment_id)
    if state["status"] not in {"prepared", "dispatching", "delivered"}:
        raise ValueError("not a live segment")
    if room.journal.route(room.route_key(state["task"]["subject"])) != state["thread"]:
        raise ValueError("stale route")
    history = cached(room.journal, state)
    return {
        "request": {
            "threadId": state["thread"],
            "maxOutputCharsPerItem": 20000,
            "turnLimit": 10,
        },
        "boundary_id": history[0]["id"] if history else None,
        "opening": state["prompt"].splitlines()[0],
    }


def read_pages(fetch, request):
    """Yield newest-first pages from an injected read_thread implementation."""
    cursor = None
    cursors = set()
    while True:
        kwargs = dict(request["request"])
        if cursor:
            kwargs["cursor"] = cursor
        page = fetch(**kwargs)
        if (
            page["thread"]["id"] != kwargs["threadId"]
            or page["thread"]["kind"] != "chatgpt"
        ):
            raise ValueError("wrong read target")
        yield dict(page, cursor=cursor)
        if any(
            (request.get("boundary_id") and turn["id"] == request["boundary_id"])
            or user_text(turn).partition("\n")[0] == request["opening"]
            for turn in page["turns"]
        ):
            return
        cursor = page["page"].get("nextCursor")
        if not cursor or cursor in cursors:
            raise ValueError("history gap or repeated cursor")
        cursors.add(cursor)


def bind(room, subject, page, marker):
    with lock(room.home):
        key = room.route_key(subject)
        active = room.journal.db.execute(
            "select thread from routes where subject=? and active=1", (key,)
        ).fetchone()
        if active:
            room.ensure_free(active["thread"])
        return room.journal.bind(key, page, marker)


def evidence(room, segment_id):
    state = room.read(segment_id)
    rows = []
    for message in reversed(cached(room.journal, state)[:-1]):
        host = user_text(message).startswith("LC_REPLY ")
        rows.append(
            {
                "id": message["id"],
                "answer": "" if host else user_text(message),
                "source": "host" if host else "student",
                "teacher": [
                    i.get("text", "")
                    for i in message["items"]
                    if i["type"] == "agentMessage"
                ],
            }
        )
    return {"segment_id": segment_id, "status": state["status"], "turns": rows}
