"""Maintain the exact set of teaching assets copied into a local installation."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "coach/runtime_assets.py"


def expected():
    names = (
        subprocess.check_output(
            [
                "git",
                "ls-files",
                "-z",
                "packages/fullstack/skill",
                "packages/exam/skill",
                "skill/coach-core",
            ],
            cwd=ROOT,
        )
        .decode()
        .split("\0")
    )
    names = sorted(
        n for n in names if n and Path(n).name not in (".gitignore", ".npmignore")
    )
    return (
        '"""Teaching assets. Regenerate with scripts/runtime_index.py --write."""\n\nASSETS = (\n'
        + "".join(f'    "{name}",\n' for name in names)
        + ")\n"
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        DEST.write_text(expected())
    elif not DEST.exists() or DEST.read_text() != expected():
        raise SystemExit("update the checked teaching asset inventory")
