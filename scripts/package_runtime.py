"""Build offline payloads with a fixed file order, timestamps, permissions and ownership."""

import gzip
import io
import platform
import shutil
import tarfile
import tempfile
from pathlib import Path

from coach import install
from coach.archive import digest
from scripts.check_public import BAD, private_markers


def check_payload(name, raw, markers):
    if name == "CoachRoom.app/Contents/MacOS/CoachRoom":
        if len(raw) > 8_000_000 or not raw.startswith(
            (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
        ):
            raise ValueError("unexpected executable format")
        text = raw.decode("utf8", "replace")
    else:
        if b"\0" in raw or len(raw) > 1_500_000:
            raise ValueError("unexpected binary asset")
        text = raw.decode("utf8")
    if BAD.search(text) or any(
        term in name or term in text or term.encode("utf-16-le") in raw
        for term in markers
    ):
        raise ValueError("restricted content in runtime asset " + name)


def build(mode, directory):
    markers = private_markers()
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        stage = Path(folder).resolve() / "build"
        name = install.assemble(stage, mode)
        doc = install.validate(stage, name)
        if any(s in name for s in markers):
            raise ValueError("restricted release name")
        target = name + ("-macos-" + platform.machine() if mode == "full" else "")
        dest = directory / ("learning-coach-" + target + ".tar.gz")
        archive = Path(folder) / "runtime.tar.gz"
        with (
            archive.open("wb") as fh,
            gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as stream,
            tarfile.open(mode="w|", fileobj=stream) as out,
        ):
            for rel in sorted(["release.json", *doc["hashes"]]):
                data = (stage / rel).read_bytes()
                if rel != "release.json" and digest(data) != doc["hashes"][rel]:
                    raise ValueError("payload changed while packaging")
                check_payload(rel, data, markers)
                member = tarfile.TarInfo(name + "/" + rel)
                member.size = len(data)
                member.mode = 0o755 if rel.endswith("/MacOS/CoachRoom") else 0o644
                out.addfile(member, io.BytesIO(data))
        archive.replace(dest)
        return dest


def artifacts(source):
    out = source.parent
    installer = out / "install_runtime.py"
    shutil.copyfile(Path(__file__).with_name(installer.name), installer)
    payloads = [source, installer, build("lite", out), build("full", out)]
    checks = {path.name: digest(path.read_bytes()) for path in payloads}
    sidecar = out / (source.name.removesuffix(".tar.gz") + "-SHA256SUMS")
    sidecar.write_text(
        "".join(f"{checksum}  {name}\n" for name, checksum in checks.items())
    )
    return checks
