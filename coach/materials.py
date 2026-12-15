"""Respond only to requests observed in a bound lesson for pre-reviewed excerpts."""

import json
import re
from pathlib import Path

from packages.bridge.bridge import FINISH, PAUSE, completed_response, user_text

from . import session
from .archive import digest, safe
from .continuity import cached
from .memory import SENSITIVE
from .workflow import lock

ID = re.compile("[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}")
ALLOWED = {
    "text": {".md", ".txt"},
    "code": {
        ".js",
        ".ts",
        ".vue",
        ".tsx",
        ".jsx",
        ".py",
        ".sql",
        ".java",
        ".go",
        ".css",
        ".html",
    },
    "answer": {".js", ".txt", ".ts", ".md"},
    "result": {".log", ".txt", ".json"},
    "page": {".pdf"},
}
REQUEST = "LC_REQUEST "
REPLY = "LC_REPLY "


def _clean(value, limit):
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= limit
        or not value.strip()
        or "\x00" in value
        or SENSITIVE.search(value)
    ):
        raise ValueError("excerpt requires local review")


def _read(binding):
    root = Path(binding["root"])
    path = safe(root, binding["file"])
    if (
        path.suffix.lower() not in ALLOWED[binding["kind"]]
        or not path.is_file()
        or any(p.startswith(".") for p in Path(binding["file"]).parts)
    ):
        raise ValueError("unsupported input")
    if binding["kind"] == "page":
        if (
            type(binding["page"]) is not int
            or binding["page"] < 1
            or binding["first"] is not None
            or binding["last"] is not None
        ):
            raise ValueError("page number and checked transcription required")
        text = binding["transcription"]
        location = "第 " + str(binding["page"]) + " 页，已核转录"
        import hashlib

        with path.open("rb") as stream:
            if not stream.read(5) == b"%PDF-":
                raise ValueError("expected a PDF source")
            stream.seek(0)
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    else:
        if (
            binding["page"] is not None
            or binding["transcription"] is not None
            or path.stat().st_size > 16_000_000
        ):
            raise ValueError("use a reviewed line range")
        raw = path.read_bytes()
        checksum = digest(raw)
        lines = raw.decode().splitlines()
        first, last = binding["first"], binding["last"]
        if (
            type(first) is not int
            or type(last) is not int
            or not 1 <= first <= last <= len(lines)
            or last - first >= 100
        ):
            raise ValueError("invalid excerpt range")
        text = "\n".join(lines[first - 1 : last])
        location = f"第 {first}–{last} 行"
    if checksum != binding["expected"]:
        raise ValueError("source has changed since review")
    _clean(text, 4500)
    if digest(text.encode()) != binding["excerpt_hash"]:
        raise ValueError("excerpt not verified")
    return dict(source=binding["label"], location=location, text=text)


def attach(
    room,
    segment_id,
    alias,
    kind,
    label,
    root,
    file,
    expected,
    excerpt_hash,
    review,
    first=None,
    last=None,
    page=None,
    transcription=None,
):
    """The local operator supplies all paths and hashes before the lesson leaves the device."""
    if not ID.fullmatch(alias) or kind not in ALLOWED or not review.strip():
        raise ValueError("unknown or unreviewed resource")
    _clean(label, 80)
    if any(c in label for c in "\n\r/\\") or not Path(root).is_absolute():
        raise ValueError("invalid display label or material directory")
    with lock(room.home):
        state = room.read(segment_id)
        task = state["task"]
        if state["status"] != "prepared" or task["mode"] == "independent":
            raise ValueError("only before non-assessment lessons")
        bindings = state.setdefault("bindings", {})
        if alias in bindings or len(bindings) >= 12:
            raise ValueError("duplicate alias or too many resources")
        binding = dict(
            root=str(Path(root).resolve()),
            file=file,
            kind=kind,
            label=label,
            expected=expected,
            excerpt_hash=excerpt_hash,
            review=review,
            first=first,
            last=last,
            page=page,
            transcription=transcription,
        )
        excerpt = _read(binding)
        bindings[alias] = binding
        task.setdefault("resources", []).append(
            dict(alias=alias, kind=kind, label=label)
        )
        state["prompt"] = session.prompt(task)
        room.save(state)
        return dict(alias=alias, preview=excerpt, segment_id=segment_id)


def _requests(room, state):
    task = state["task"]
    if (
        state["status"] != "delivered"
        or task["mode"] == "independent"
        or room.journal.route(room.route_key(task["subject"])) != state["thread"]
    ):
        raise ValueError("not an active teaching route")
    history = cached(room.journal, state)
    if not history:
        raise ValueError("no native evidence")
    result = {}
    for turn in reversed(history):
        message = user_text(turn)
        if message.strip() in FINISH | PAUSE:
            raise ValueError("lesson ended, process the receipt")
        if message.startswith(REPLY):
            matched = [
                p
                for p in result.values()
                if p.get("reply_hash") == digest(message.encode())
                and p["status"] == "claimed"
            ]
            if len(matched) != 1:
                raise ValueError("unverified or duplicated material response")
            matched[0].update(status="delivered", delivered_turn=turn["id"])
        if not any(i.get("type") == "agentMessage" for i in turn["items"]):
            continue
        reply = session.wire_text(completed_response(turn))
        if not reply.startswith(REQUEST):
            continue
        if len(reply) > 600:
            raise ValueError("invalid request size")
        request = session.wire_object(reply[len(REQUEST) :])
        if (
            not isinstance(request, dict)
            or set(request) != {"task_id", "segment_id", "request", "alias"}
            or any(not isinstance(s, str) for s in request.values())
        ):
            raise ValueError("invalid resource request")
        key = request["request"]
        alias = request["alias"]
        if (
            any(task[k] != request[k] for k in ("task_id", "segment_id"))
            or not ID.fullmatch(key)
            or key in result
            or alias not in state.get("bindings", {})
        ):
            raise ValueError("unrecognized or repeated request")
        claim = state.get("resource_claims", {}).get(key)
        if claim and claim["turn"] != turn["id"]:
            raise ValueError("request origin changed")
        result[key] = dict(
            request=key,
            alias=alias,
            turn=turn["id"],
            status="claimed" if claim else "pending",
            reply_hash=claim["hash"] if claim else None,
        )
    return result, history[0]["id"]


def requests(room, segment_id):
    with lock(room.home):
        items, head = _requests(room, room.read(segment_id))
        return [
            dict(
                **item, actionable=item["status"] == "pending" and item["turn"] == head
            )
            for item in items.values()
        ]


def claim(room, segment_id, request):
    with lock(room.home):
        state = room.read(segment_id)
        items, head = _requests(room, state)
        entry = items.get(request)
        if not entry or entry["status"] != "pending" or entry["turn"] != head:
            raise ValueError("read back before acting on a material request")
        binding = state["bindings"][entry["alias"]]
        task = state["task"]
        message = dict(
            task_id=task["task_id"],
            segment_id=segment_id,
            request=request,
            alias=entry["alias"],
            kind=binding["kind"],
            excerpt=_read(binding),
        )
        prompt = REPLY + json.dumps(message, ensure_ascii=False, sort_keys=True)
        state.setdefault("resource_claims", {})[request] = dict(
            turn=head, hash=digest(prompt.encode())
        )
        room.save(state)
        return dict(threadId=state["thread"], prompt=prompt)
