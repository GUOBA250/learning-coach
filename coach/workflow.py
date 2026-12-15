"""Durable lesson workflow. The transcript is evidence, not authorization to grade."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

from packages.bridge.bridge import (
    Bridge,
    load_checker,
    locate_rows,
    update_ledger,
    uuid_text,
    write_object,
)

from . import evidence, session
from .common import lock


class Classroom:
    def __init__(self, home, journal):
        self.home = home / "lessons"
        self.journal = journal

    def ensure_free(self, thread):
        for path in self.home.glob("*.json"):
            state = self.read(path.stem)
            if state["thread"] == thread and state["status"] in (
                "prepared",
                "dispatching",
                "delivered",
            ):
                raise ValueError("a lesson is already open in this conversation")

    def route_key(self, subject):
        from .catalog import Catalog

        catalog = Catalog(self.home.parent)
        if catalog.path(subject).exists():
            return catalog.get(subject).route or subject
        return subject

    def path(self, ident):
        return self.home / (uuid_text(ident) + ".json")

    def read(self, ident):
        path = self.path(ident)
        if path.is_symlink():
            raise ValueError("unexpected lesson path")
        state = json.loads(path.read_bytes())
        if state["task"]["segment_id"] != ident:
            raise ValueError("inconsistent lesson id")
        return state

    def save(self, state):
        write_object(self.path(state["task"]["segment_id"]), state)
        return state

    def start(
        self,
        workspace=None,
        ledger=None,
        resume=None,
        review_refs=None,
        trials=None,
        **request,
    ):
        if "previous" in request:
            raise ValueError("resume with a local checkpoint id")
        if resume:
            from .continuity import resume as continue_lesson

            prior = self.read(resume)["task"]
            if any(
                request.get(k, prior[k]) != prior[k]
                for k in ("subject", "strategy", "mode", "items", "goal")
            ):
                raise ValueError("lesson changed")
            return continue_lesson(
                self,
                resume,
                request["minutes"],
                **{
                    k: request[k]
                    for k in ("materials", "profile", "criteria")
                    if k in request
                },
            )
        with lock(self.home):
            task = session.prepare(**request)
            route_key = self.route_key(task["subject"])
            route = self.journal.route(route_key)
            self.ensure_free(route)
            state = {
                "status": "prepared",
                "thread": route,
                "route_key": route_key,
                "task": task,
            }
            if ledger:
                if task["strategy"] != "fullstack":
                    raise ValueError("only fullstack lessons use these ledgers")
                root = Path(workspace).resolve()
                rows = locate_rows(
                    root, load_checker(), ledger, [i["id"] for i in task["items"]]
                )
                state.update(ledger=ledger, workspace=str(root), rows=rows)
                if review_refs:
                    if task["mode"] != "review" or set(review_refs) != set(rows):
                        raise ValueError("invalid review mapping")
                    pending = {e["reference"]: e for e in evidence.pending(root)}
                    for i in task["items"]:
                        original = pending.get(review_refs[i["id"]], {})
                        if original.get("ledger") != ledger or any(
                            original.get(k) != i.get(k)
                            for k in ("id", "question", "answer", "gap")
                        ):
                            raise ValueError("review evidence changed")
                    state["review_refs"] = review_refs
                    if trials:
                        from .improvements import trials_for

                        if trials != trials_for(root, ledger, review_refs) or not all(
                            t["instruction"] in task["criteria"] for t in trials
                        ):
                            raise ValueError("trial baseline changed")
                        state["trials"] = trials
            state["prompt"] = session.prompt(task)
            return self.save(state)

    def reconcile(self, state, doc, seen=None):
        from .continuity import cached

        seen = set() if seen is None else seen
        ident = state["task"]["segment_id"]
        if ident in seen:
            raise ValueError("cyclic lesson history")
        seen.add(ident)
        result = session.receipt(state["task"], doc)
        sources = {
            i["id"]: state["task"]["segment_id"]
            for i in result["items"]
            if i["outcome"] != "not_started"
        }
        if state.get("predecessor"):
            prior = self.read(state["predecessor"])
            if any(
                prior["task"][k] != state["task"][k]
                for k in ("task_id", "subject", "mode", "strategy", "items")
            ):
                raise ValueError("inconsistent lesson chain")
            if prior.get("receipt"):
                previous = self.reconcile(
                    prior, {"turns": cached(self.journal, prior)}, seen
                )
                if previous != prior["receipt"]:
                    raise ValueError("earlier classroom evidence changed")
                earlier = {i["id"]: i for i in previous["items"]}
                for pos, current in enumerate(result["items"]):
                    key = current["id"]
                    if (
                        current["outcome"] == "not_started"
                        and earlier[key]["outcome"] != "not_started"
                    ):
                        result["items"][pos] = earlier[key]
                        sources[key] = previous.get("sources", {}).get(
                            key, prior["task"]["segment_id"]
                        )
        result["sources"] = sources
        return result

    def sync(self, segment_id, pages, close=False):
        with lock(self.home):
            state = self.read(segment_id)
            task = state["task"]
            key = state.get("route_key", task["subject"])
            if self.route_key(task["subject"]) != key or state[
                "thread"
            ] != self.journal.route(key):
                raise ValueError("retired conversation")
            if state["status"] in {"cancelled", "interrupted"}:
                raise ValueError("inactive lesson")
            if state["status"] in {"checkpoint", "finish", "imported"}:
                return {
                    "added": 0,
                    "status": state["status"],
                    "receipt": state["receipt"],
                }
            count, doc = self.journal.sync(key, pages, state["prompt"])
            state["status"] = "delivered"
            if close:
                self.save(state)
                state["receipt"] = self.reconcile(state, doc)
                state["status"] = state["receipt"]["kind"]
            self.save(state)
            return {
                "added": count,
                "status": state["status"],
                "receipt": state.get("receipt"),
            }

    def import_lesson(self, segment_id, today, due):
        from .memory import capture_lesson

        with lock(self.home):
            state = self.read(segment_id)
            if state["task"]["strategy"] != "fullstack":
                from .subject import import_general

                return import_general(self, state, today, due)
            if state["task"]["mode"] == "independent":
                raise ValueError("independent answers need separate verification")
            if state["status"] == "imported":
                if state["study_day"] != today or state.get("due", due) != due:
                    raise ValueError("previous import dates differ")
                capture_lesson(self.journal, state)
                return state["reviews"]
            task = state["task"]
            if (
                state["status"] != "finish"
                or task["strategy"] != "fullstack"
                or "ledger" not in state
            ):
                raise ValueError("not a completed tutoring session")
            day, review = date.fromisoformat(today), date.fromisoformat(due)
            if review <= day:
                raise ValueError("independent assessment must be later")
            from .continuity import cached

            if (
                self.reconcile(state, {"turns": cached(self.journal, state)})
                != state["receipt"]
            ):
                raise ValueError("receipt does not match original turns")
            results = [
                {"item_id": i["id"], "outcome": i["outcome"]}
                for i in state["receipt"]["items"]
                if i["outcome"] in {"explained", "assisted_pass", "unresolved"}
            ]
            root = Path(state["workspace"])
            key = task["items"][0]["id"]
            legacy = {
                "ledger": state["ledger"],
                "task_id": task["task_id"],
                "item_id": key,
                "batch_rows": state["rows"],
                "row_at_pause": state["rows"][key],
            }
            with Bridge(root).locked():
                state["reviews"] = (
                    update_ledger(root, legacy, results, day, review) if results else {}
                )
                if load_checker().audit(root, day)["errors"]:
                    raise ValueError("post-write audit failed")
                evidence.link_review(root, state)
            state.update(
                status="imported",
                imported_at=datetime.now(timezone.utc).isoformat(),
                study_day=day.isoformat(),
                due=due,
            )
            self.save(state)
            capture_lesson(self.journal, state)
            return state["reviews"]

    def check_origin(self, event, workspace=None):
        """Reject a mismatched native answer before it can affect a ledger."""
        from .continuity import cached

        key = event["id"]
        prefix, task_id, item_id = event["reference"].split("/", 2)
        if (
            prefix != "LC-INDEPENDENT"
            or item_id != key
            or event["phase"] != "independent"
            or event.get("hints")
        ):
            raise ValueError("invalid independent reference")
        with lock(self.home):
            found = []
            for path in self.home.glob("*.json"):
                lesson = self.read(path.stem)
                if lesson["task"]["task_id"] == task_id and lesson["status"] in {
                    "finish",
                    "imported",
                }:
                    found.append(lesson)
            if len(found) != 1:
                raise ValueError("expected one completed independent lesson")
            state = found[0]
            task = state["task"]
            fullstack = task["strategy"] == "fullstack"
            if (
                task["mode"] != "independent"
                or event.get("course") != task["subject"]
                or fullstack != (workspace is not None)
                or fullstack
                and (
                    not state.get("ledger")
                    or state["ledger"] != event["ledger"]
                    or Path(state["workspace"]).resolve() != Path(workspace).resolve()
                )
                or state.get("study_day", event["day"]) != event["day"]
            ):
                raise ValueError("source does not match this course")
            receipt = self.reconcile(state, {"turns": cached(self.journal, state)})
            spec = {i["id"]: i["question"] for i in task["items"]}
            row = next((i for i in receipt["items"] if i["id"] == key), None)
            if (
                not row
                or receipt != state["receipt"]
                or spec[key] != event["question"]
                or not row["answer"].strip()
                or row["answer"] != event["answer"]
                or row["outcome"] == "unresolved"
                and (
                    event.get("outcome") == "met"
                    or event.get("score") == 2
                    or event.get("correct")
                )
            ):
                raise ValueError("native evidence mismatch")

    def verify_independent(self, segment_id, day, references):
        """Link, never grade, native independent answers to the host's reviewed original evidence."""
        from .continuity import cached
        from .subject import history

        date.fromisoformat(day)
        with lock(self.home):
            state = self.read(segment_id)
            task = state["task"]
            if task["mode"] != "independent" or state["status"] not in {
                "finish",
                "imported",
            }:
                raise ValueError("not an independently completed lesson")
            if state["status"] == "imported":
                if (
                    state.get("independent_refs") != references
                    or state["study_day"] != day
                ):
                    raise ValueError("conflicting independent verification")
                return state["reviews"]
            receipt = self.reconcile(state, {"turns": cached(self.journal, state)})
            if receipt != state["receipt"]:
                raise ValueError("verify the original conversation")
            items = {i["id"]: i for i in receipt["items"] if i["answer"].strip()}
            if set(references) != set(items) or len(set(references.values())) != len(
                references
            ):
                raise ValueError("one distinct reviewed answer per response")
            course = task["subject"]
            questions = {i["id"]: i["question"] for i in task["items"]}
            if task["strategy"] == "fullstack":
                if not state.get("ledger"):
                    raise ValueError("independent assessment needs its original ledger")
                docs, _ = evidence.checked_history(state["workspace"])
                answers = {
                    doc["event"]["reference"]: doc["event"]
                    for doc in docs
                    if doc["event"]["ledger"] == state["ledger"]
                }
            else:
                answers = {
                    doc["reference"]: dict(item, day=doc["day"], course=course)
                    for doc in history(self.home.parent, course, day)
                    for item in doc["items"]
                }
            for key, item in items.items():
                reference = references[key]
                answer = answers.get(reference)
                if (
                    not answer
                    or answer.get("course") != course
                    or answer["id"] != key
                    or answer["answer"] != item["answer"]
                    or answer["day"] != day
                    or answer["phase"] != "independent"
                    or answer["question"] != questions[key]
                    or reference != f"LC-INDEPENDENT/{task['task_id']}/{key}"
                ):
                    raise ValueError("independent evidence mismatch")
            state.update(
                status="imported",
                study_day=day,
                independent_refs=references,
                imported_at=datetime.now(timezone.utc).isoformat(),
                reviews=dict(references),
            )
            self.save(state)
            return state["reviews"]
