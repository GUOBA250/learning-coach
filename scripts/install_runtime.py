"""Install an offline runtime. Requires the expected archive SHA-256 from a trusted source."""

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

LIMIT = 32 * 1024 * 1024
NAME = re.compile(r"\d+\.\d+\.\d+(?:-[a-z0-9.]+)?-(?:lite|full)")


def unpack(payload, stage):
    stage.mkdir(mode=0o700)
    name = None
    seen = set()
    size = 0
    with tarfile.open(mode="r:gz", fileobj=io.BytesIO(payload)) as bundle:
        for member in bundle:
            path = PurePosixPath(member.name)
            size += member.size
            if (
                not member.isfile()
                or member.size < 0
                or size > LIMIT
                or member.name != str(path)
                or len(path.parts) < 2
                or len(seen) >= 1500
                or ".." in path.parts
                or path.is_absolute()
                or "\\" in member.name
                or any(part.startswith(".") for part in path.parts)
                or "__pycache__" in path.parts
                or path.suffix == ".pyc"
                or not NAME.fullmatch(path.parts[0])
                or (name and name != path.parts[0])
                or member.name in seen
            ):
                raise ValueError("invalid runtime archive member")
            name = path.parts[0]
            seen.add(member.name)
            out = stage.joinpath(*path.parts[1:])
            out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with out.open("xb") as stream:
                stream.write(bundle.extractfile(member).read())
            out.chmod(
                0o755
                if path.parts[1:] == ("CoachRoom.app", "Contents", "MacOS", "CoachRoom")
                else 0o644
            )
    if not name or not (stage / "release.json").is_file():
        raise ValueError("missing release manifest")
    return name


def deploy(artifact, home, sha256):
    if sys.version_info < (3, 11):
        raise ValueError("Python 3.11+ required")
    if (
        not re.fullmatch("[0-9a-f]{64}", sha256)
        or artifact.is_symlink()
        or artifact.stat().st_size > LIMIT
    ):
        raise ValueError("expected a regular archive and its SHA-256")
    payload = artifact.read_bytes()
    if hashlib.sha256(payload).hexdigest() != sha256:
        raise ValueError("archive checksum mismatch")
    home = home.expanduser().resolve()
    releases = home / "releases"
    if releases.is_symlink():
        raise ValueError("unexpected release directory")
    releases.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=releases) as tmp:
        stage = Path(tmp) / "runtime"
        name = unpack(payload, stage)
        # Only verified archive bytes are added to the isolated interpreter's module path.
        program = """
import json,sys
from pathlib import Path
stage,home,name=Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]
sys.path.insert(0,str(stage))
from coach.install import activate,validate
from coach.common import lock
target=home/"releases"/name
doc=validate(stage,name)
with lock(target.parent):
    if target.is_symlink():
        raise ValueError("unexpected version link")
    if target.exists():
        if validate(target,name)!=doc:
            raise ValueError("different content for the same version")
    else:
        stage.rename(target)
previous=activate(home,name)
print(json.dumps(dict(active=name,previous=previous)))
"""
        output = subprocess.check_output(
            [sys.executable, "-I", "-B", "-c", program, str(stage), str(home), name],
            cwd=tmp,
        )
        return json.loads(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive", type=Path)
    cli.add_argument("--home", type=Path, required=True)
    cli.add_argument("--sha256", required=True)
    args = cli.parse_args()
    try:
        print(json.dumps(deploy(args.archive, args.home, args.sha256)))
    except (
        ValueError,
        OSError,
        tarfile.TarError,
        subprocess.CalledProcessError,
    ) as err:
        raise SystemExit(str(err)) from None
