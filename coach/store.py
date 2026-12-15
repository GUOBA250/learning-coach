"""Local evidence journal. Never shared with another account or written as grades."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import uuid4

from packages.bridge.bridge import user_text, uuid_text

from .rules import concept


class Journal:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink():
            raise ValueError("unexpected journal symlink")
        if not path.exists():
            path.touch(mode=0o600, exist_ok=True)

        self.db = sqlite3.connect(path, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("lc_concept", 1, concept, deterministic=True)
        version = self.db.execute("pragma user_version").fetchone()[0]
        if version not in (0, 1, 2):
            self.db.close()
            raise ValueError("unsupported journal version")
        if version == 1:
            old_copy = path.with_name(f"{path.name}.v1-{uuid4()}.bak")
            old_copy.touch(mode=0o600, exist_ok=False)
            with closing(sqlite3.connect(old_copy)) as prior:
                self.db.backup(prior)
                if prior.execute("pragma integrity_check").fetchone()[0] != "ok":
                    raise ValueError("migration backup failed")
        if version == 2:
            return
        self.db.executescript("""
        begin immediate;

        create table if not exists memory(
          id integer primary key, scope text, subject text, name text, value text,
          source text, verified text, confidence real, expires text, locked integer);
        create table if not exists routes(
          thread text primary key, subject text, active integer);
        create unique index if not exists current_route on routes(subject) where active=1;
        create table if not exists turns(
          thread text, id text, body text, primary key(thread,id));
        create table if not exists segments(
          thread text, opening text, ids text, primary key(thread,opening));
        create table if not exists reports(day text primary key, evidence text);
        create index if not exists memory_subject on memory(subject,scope,name,verified);
        create table if not exists transfer(
          id integer primary key, source_id integer, target text, method text, relation text,
          evidence text, day text, unique(source_id,target,method));
        create table if not exists transfer_result(
          id integer primary key, trial integer, helped integer, evidence text, day text);
        create index if not exists results_by_trial on transfer_result(trial,day);
        pragma user_version=2;
        commit;
        """)

    def remember(
        self,
        scope,
        subject,
        name,
        value,
        source,
        verified,
        confidence,
        expires=None,
        locked=False,
        approval=None,
    ):
        if scope not in ("global", "subject", "topic", "lesson", "history"):
            raise ValueError("scope")
        if (
            not all(
                isinstance(s, str) and s.strip() for s in (subject, name, value, source)
            )
            or type(locked) is not bool
            or type(confidence) not in (int, float)
            or not 0 <= confidence <= 1
        ):
            raise ValueError("evidence")
        if (scope == "global") != (subject == "*") or expires and expires < verified:
            raise ValueError("scope or validity")
        key = concept(name)
        with self.db as db:
            db.execute("begin immediate")
            locked_names = db.execute(
                """select * from memory where id in (
                select max(id) from memory where lc_concept(name)=? and (subject=? or subject='*' or ?='*')
                group by subject,scope,lc_concept(name)) and locked=1 and (expires is null or expires>=?)""",
                (key, subject, subject, verified.isoformat()),
            ).fetchall()
            if any(
                r["scope"] != scope or r["subject"] != subject for r in locked_names
            ):
                raise ValueError(
                    "change the original explicit rule instead of shadowing it"
                )
            prev = db.execute(
                "select * from memory where scope=? and subject=? and lc_concept(name)=? "
                "order by id desc limit 1",
                (scope, subject, key),
            ).fetchone()
            if prev and (
                verified.isoformat() < prev["verified"]
                or prev["locked"]
                and (not prev["expires"] or prev["expires"] >= verified.isoformat())
                and not (approval and approval.strip())
            ):
                raise ValueError("older evidence or missing approval")
            if (
                prev
                and prev["locked"]
                and prev["expires"]
                and prev["expires"] < verified.isoformat()
            ):
                # A temporary rule has ended. Its old version remains immutable.
                prev = None
            if approval:
                source += " / " + approval
            cursor = db.execute(
                "insert into memory values(null,?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    subject,
                    name,
                    value,
                    source,
                    verified.isoformat(),
                    confidence,
                    expires.isoformat() if expires else None,
                    int(locked or bool(prev and prev["locked"])),
                ),
            )

            return cursor.lastrowid

    def recall(self, subject, today):
        rows = self.db.execute(
            """select * from memory where id in
            (select max(id) from memory where subject in (?, '*') and verified<=?
             group by scope, subject, lc_concept(name)) and (expires is null or expires>=?)""",
            (subject, today.isoformat(), today.isoformat()),
        )
        result = []
        for row in rows:
            age = (today - date.fromisoformat(row["verified"])).days
            weight = row["confidence"] * (1 if row["locked"] else 90 / (90 + age))
            result.append(dict(row, weight=weight))
        protected = {concept(item["name"]) for item in result if item["locked"]}
        return sorted(
            (
                item
                for item in result
                if item["locked"] or concept(item["name"]) not in protected
            ),
            key=lambda item: (-item["locked"], -item["weight"], -item["id"]),
        )

    def bind(self, subject, page, marker):
        thread = page["thread"]
        ident = uuid_text(thread["id"])
        if (
            thread["kind"] != "chatgpt"
            or not marker.strip()
            or not subject.strip()
            or sum(
                user_text(t) == marker
                for t in page["turns"]
                if t["status"] == "completed"
                and not any(i.get("truncated") for i in t["items"])
            )
            != 1
        ):
            raise ValueError("unverified target")
        with self.db as db:
            db.execute("begin immediate")
            if db.execute("select 1 from routes where thread=?", (ident,)).fetchone():
                raise ValueError("thread already used")
            db.execute("update routes set active=0 where subject=?", (subject,))
            db.execute("insert into routes values(?,?,1)", (ident, subject))
        return ident

    def detach(self):
        with self.db as db:
            db.execute("update routes set active=0")

    def route(self, subject):
        row = self.db.execute(
            "select thread from routes where subject=? and active=1", (subject,)
        ).fetchone()
        if not row:
            raise ValueError("verify a new native conversation")
        return row[0]

    def sync(self, subject, pages, opening):
        """Input is newest first, stopping at the exact task opening. No unrelated chat."""
        if not opening.strip():
            raise ValueError("missing opening")
        with self.db as db:
            db.execute("begin immediate")
            ident = self.route(subject)
            boundary = db.execute(
                "select ids from segments where thread=? and opening=?",
                (ident, opening),
            ).fetchone()
            prior = json.loads(boundary[0]) if boundary else []
            head = prior[0] if prior else None
            transcript = []
            seen = set()
            added = 0
            cursor = None
            for number, page in enumerate(pages):
                if "cursor" in page and page["cursor"] != cursor:
                    raise ValueError("missing page in cursor chain")
                if number and cursor is False:
                    raise ValueError("unexpected page after end")
                cursor = page["page"].get(
                    "nextCursor",
                    False if page["page"].get("hasMore") is False else None,
                )
                if (
                    page["thread"]["id"] != ident
                    or page["thread"]["kind"] != "chatgpt"
                    or page["page"]["order"] != "newest_first"
                ):
                    raise ValueError("unexpected conversation")
                for turn in page["turns"]:
                    if turn["status"] != "completed" or any(
                        i.get("truncated")
                        or any(
                            part.get("truncated")
                            for part in i.get("content", [])
                            if isinstance(part, dict)
                        )
                        for i in turn["items"]
                    ):
                        raise ValueError("incomplete turn")
                    if not turn.get("id") or not isinstance(turn["id"], str):
                        raise ValueError("missing turn id")
                    text = user_text(turn)
                    if text.startswith(("LC2 ", "LCB_TASK ")) and text != opening:
                        raise ValueError("unexpected task boundary")
                    body = json.dumps(turn["items"], sort_keys=True, ensure_ascii=False)
                    saved = db.execute(
                        "select body from turns where thread=? and id=?",
                        (ident, turn["id"]),
                    ).fetchone()
                    if saved and saved[0] != body:
                        raise ValueError("edited turn, review transcript")
                    if not saved:
                        db.execute(
                            "insert into turns values(?,?,?)", (ident, turn["id"], body)
                        )
                        added += 1
                    if turn["id"] in seen:
                        continue
                    seen.add(turn["id"])
                    transcript.append(turn)
                    if user_text(turn) == opening or turn["id"] == head:
                        if turn["id"] == head:
                            for cached in prior[1:]:
                                if cached in seen:
                                    raise ValueError("out-of-order history")
                                row = db.execute(
                                    "select body from turns where thread=? and id=?",
                                    (ident, cached),
                                ).fetchone()
                                if not row:
                                    raise ValueError("missing cached turn")
                                transcript.append(
                                    {
                                        "id": cached,
                                        "status": "completed",
                                        "items": json.loads(row[0]),
                                    }
                                )
                        if user_text(transcript[-1]) != opening:
                            raise ValueError("invalid boundary")
                        db.execute(
                            "insert or replace into segments values(?,?,?)",
                            (ident, opening, json.dumps([t["id"] for t in transcript])),
                        )
                        return added, {"thread": page["thread"], "turns": transcript}
            raise ValueError("missing opening, read more pages")

    def friday(self, day, closed, report):
        if day.weekday() != 4 or not closed or not report.strip():
            return False
        with self.db as db:
            return bool(
                db.execute(
                    "insert or ignore into reports values(?,?)",
                    (day.isoformat(), report),
                ).rowcount
            )
