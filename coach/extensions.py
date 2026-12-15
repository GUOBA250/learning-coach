"""Optional trusted, local-only hooks. Never run a path provided by a transcript."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from packages.bridge.bridge import write_object

from .archive import digest
from .common import lock


def _path(home, key):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,60}", key):
        raise ValueError("invalid extension identifier")
    return home / "extensions" / (key + ".json")


def register(home, key, script, expected, evidence):
    """Trust is granted by the local operator after reading this exact file."""
    path = Path(script)
    if (
        path.suffix != ".py"
        or not path.is_absolute()
        or path.is_symlink()
        or not evidence.strip()
    ):
        raise ValueError("only reviewed local Python hooks")
    if digest(path.read_bytes()) != expected:
        raise ValueError("hook checksum mismatch")
    with lock(home / "extensions"):
        write_object(
            _path(home, key),
            dict(script=str(path.resolve()), sha256=expected, evidence=evidence),
        )
    return key


def invoke(home, key, data):
    config = json.loads(_path(home, key).read_bytes())
    code = Path(config["script"]).read_bytes()
    if digest(code) != config["sha256"]:
        raise ValueError("hook changed since review")
    # The script is trusted user code. Isolation below avoids ambient imports, it is not a sandbox.
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "hook.py"
        copy.write_bytes(code)
        output = subprocess.run(
            [sys.executable, "-I", "-S", str(copy)],
            input=json.dumps(data).encode(),
            cwd=tmp,
            env={},
            capture_output=True,
            check=True,
            timeout=5,
        ).stdout
        if len(output) > 16000:
            raise ValueError("hook output too large")
    result = json.loads(output)
    if not isinstance(result, dict) or set(result) - {"feedback", "observations"}:
        raise ValueError("hooks may only suggest feedback and observations")
    if not all(isinstance(x, str) for x in result.values()):
        raise ValueError("text only")
    return result
