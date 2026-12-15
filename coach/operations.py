"""Evidence-led maintenance and locally managed, opt-in backup worker."""

import json
import plistlib
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from packages.bridge.bridge import uuid_text, write_object

from .common import lock


def change(
    home, stage, evidence, ident=None, rollback=None, approval=None, touches_rule=False
):
    phases = {
        "proposed": {"backed_up", "withdrawn"},
        "backed_up": {"tested", "failed"},
        "tested": {"deployed", "failed"},
        "deployed": {"observed", "reverted"},
        "observed": {"reverted"},
        "failed": {"reverted"},
    }
    if not evidence.strip():
        raise ValueError("missing evidence")
    with lock(home / "changes"):
        if ident is None:
            if stage != "proposed" or not rollback:
                raise ValueError("record proposal and rollback first")
            ident = str(uuid4())
            data = {
                "id": ident,
                "history": [],
                "rollback": rollback,
                "touches_rule": touches_rule,
            }
        else:
            data = json.loads(
                (home / "changes" / (uuid_text(ident) + ".json")).read_bytes()
            )
            prior = data["history"][-1]["stage"]
            if stage not in phases.get(prior, set()):
                raise ValueError("invalid transition")
        if (
            data["touches_rule"]
            and stage == "backed_up"
            and not (approval and approval.strip())
        ):
            raise ValueError("explicit rule requires user approval")
        data["history"].append(
            {
                "stage": stage,
                "evidence": evidence,
                "approval": approval,
                "at": datetime.now(timezone.utc).isoformat(),
            }
        )
        write_object(home / "changes" / (ident + ".json"), data)
        return data


def worker_config(home, repo):
    """Emit a launchd manifest for a verified installation. No service registration here."""
    from . import vault

    vault.destination(home, repo)[0].verify()
    gh = Path(shutil.which("gh")).resolve()
    home = home.resolve()
    if not (home / "current/coach/operations.py").is_file():
        raise ValueError("full installation required")
    queue = home / "outbox"
    if queue.is_symlink():
        raise ValueError("unsafe outbox")
    queue.mkdir(mode=0o700, exist_ok=True)
    doc = {
        "Label": "org.learningcoach.backup",
        "ProgramArguments": [sys.executable, "-m", "coach.operations", str(home), repo],
        "WorkingDirectory": str(home / "current"),
        "EnvironmentVariables": {"PATH": str(gh.parent) + ":/usr/bin:/bin"},
        "WatchPaths": [str(queue)],
        "StartInterval": 3600,
        "ThrottleInterval": 30,
        "RunAtLoad": True,
        "ProcessType": "Background",
    }
    target = home / "org.learningcoach.backup.plist"
    target.write_bytes(plistlib.dumps(doc))
    return target


def worker(home, repo):
    from . import vault

    return vault.process(home, repo)


if __name__ == "__main__":
    worker(Path(sys.argv[1]), sys.argv[2])
