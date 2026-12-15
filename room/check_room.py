"""Cross-process smoke: consume actual desktop files and prepare a host exercise."""

import os
import sys
from pathlib import Path

from coach.__main__ import run


def check(stage):
    root = Path(os.environ["ROOM_SMOKE_ROOT"]).resolve()
    home = root.parent / "state"

    def call(op, **kw):
        return run(op, dict(root=str(root), **kw), home)

    jobs = call("pending")
    if stage == "prepare":
        assert [(j["exercise"], j["kind"]) for j in jobs] == [
            ("PromiseAll", "help"),
            ("PromiseAll", "submit"),
            ("Debounce", "submit"),
        ]
        assert not jobs[0]["helped_before"] and jobs[1]["helped_before"]
        assert jobs[0]["revision"] == jobs[1]["revision"] == jobs[0]["first_revision"]
        for item in jobs:
            assert all(x["ok"] for x in item["report"]["rows"])
            call("ack", id=item["id"], evidence="read in isolated smoke")
        assert not call("pending")
        result = call(
            "prepare-practice",
            exercise="Throttle",
            mode="independent",
            reference="smoke-third",
        )
        assert result["status"] == "created"
    elif stage == "check":
        assert len(jobs) == 1
        current = call("practice-view", include_code=True)
        request = call(
            "practice-action",
            text="我写好了",
            **{k: current[k] for k in ("revision", "exercise", "attempt")},
        )
        assert (
            request == jobs[0]
            and request["exercise"] == "Throttle"
            and request["mode"] == "independent"
        )
        assert not request["helped_before"] and len(request["report"]["rows"]) == 5
        assert current["code"] == request["code"]
        call("ack", id=request["id"], evidence="read in smoke")
        call("ack", id=request["id"], status="assessed", evidence="simulated receipt")
        assert not call("pending")
        print(
            "Same code, same request and separate submission, help, delivery and assessment states"
        )
    else:
        raise ValueError(stage)


if __name__ == "__main__":
    check(sys.argv[1])
