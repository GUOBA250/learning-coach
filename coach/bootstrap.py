"""Initialize an empty workspace, never overwrite existing evidence."""

import tempfile
from datetime import date
from pathlib import Path

from packages.bridge.bridge import load_checker


def initialize(path):
    target = Path(path).resolve()
    if target.exists():
        raise ValueError("new directory required")
    checker = load_checker()
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "workspace"
        stage.mkdir(mode=0o700)
        for name in checker.FILES:
            text = "\n".join(
                [
                    "# " + Path(name).stem,
                    "",
                    checker.START,
                    "| " + " | ".join(checker.REQUIRED) + " |",
                    "| " + " | ".join(["---"] * len(checker.REQUIRED)) + " |",
                    checker.END,
                    "",
                    "## 历史证据",
                    "",
                ]
            )
            (stage / name).write_text(text)
        result = checker.audit(stage, date.today())
        if result["errors"]:
            raise ValueError(result["errors"])
        stage.rename(target)
    return result["当前记录数"]


def audit(workspace, today):
    root = Path(workspace).resolve()
    checker = load_checker()
    summary = checker.audit(root, today)
    if summary["errors"]:
        raise ValueError(summary["errors"])
    snapshots = sorted(
        p.name
        for p in root.glob("学习进度快照-????-??-??.md")
        if checker.recorded_date(p.stem.split("-", 1)[1]) is not None
    )
    return {
        "records": summary["当前记录数"],
        "latest": snapshots[-1] if snapshots else None,
        "due": summary["逾期或今日到期"],
        "algorithm_queue": summary["算法在循环"],
        "allow_new_algorithm": len(summary["算法在循环"]) < 5,
        "coverage_warnings": summary["warnings"],
    }
