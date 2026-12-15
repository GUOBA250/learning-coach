"""Build a clean public lineage. Never push the private development history."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

if __package__:
    from .check_public import check_tree, git, private_markers, validate
else:
    from check_public import check_tree, git, private_markers, validate


def check_metadata(sha, cwd):
    raw = git("cat-file", "commit", sha, cwd=cwd)
    author = rb"Learning Coach <build@learning-coach\.invalid> [0-9]+ [+-]\d{4}\n"
    if not re.fullmatch(
        rb"tree [0-9a-f]{40,64}\n(?:parent [0-9a-f]{40,64}\n)?author "
        + author
        + rb"committer "
        + author
        + rb"\nRelease \d+\.\d+\.\d+(?:-[a-z0-9.]+)?\n",
        raw,
    ):
        raise ValueError("unverified public commit metadata")


def candidate(version, public_history, artifact):
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[a-z0-9.]+)?", version):
        raise ValueError("invalid version")
    if git("status", "--porcelain"):
        raise ValueError("clean worktree required")
    tree = git("rev-parse", "HEAD^{tree}").decode().strip()
    check_tree(tree)
    prefix = "learning-coach-" + version
    markers = private_markers()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        tar = base / "source.tar.gz"
        git(
            "archive",
            "--format=tar.gz",
            "--prefix=" + prefix + "/",
            "-o",
            str(tar),
            "HEAD",
        )
        with tarfile.open(tar) as source:
            for item in source:
                if item.isdir() or item.type == tarfile.XGLTYPE:
                    continue
                if not item.isfile() or not item.name.startswith(prefix + "/"):
                    raise ValueError("unsafe archive member")
                validate(
                    item.name[len(prefix) + 1 :],
                    source.extractfile(item).read(),
                    markers,
                )
            source.extractall(base, filter="data")
        stage = base / prefix
        git("init", "-q", "-b", "main", cwd=stage)
        git("add", "--force", ".", cwd=stage)
        if git("write-tree", cwd=stage).decode().strip() != tree:
            raise ValueError("public tree differs from verified source tree")
        if not public_history.exists():
            git("init", "--bare", "-q", "-b", "main", str(public_history))
        if (
            git("rev-parse", "--is-bare-repository", cwd=public_history).strip()
            != b"true"
        ):
            raise ValueError("a separate public history is required")
        git("remote", "add", "public", str(public_history.resolve()), cwd=stage)
        git("fetch", "-q", "public", "--tags", cwd=stage)
        tags = git("tag", "-l", "v" + version, cwd=stage).decode().split()
        parents = []
        bases = git("branch", "--list", "--remotes", "public/main", cwd=stage)
        if bases:
            parents = ["-p", "public/main"]
            seen = set()
            for sha in git("rev-list", "public/main", cwd=stage).decode().split():
                check_tree(sha, cwd=stage, seen=seen)
                check_metadata(sha, stage)
        if tags:
            if (
                git("rev-parse", tags[0] + "^{tree}", cwd=stage).decode().strip()
                != tree
            ):
                raise ValueError("version already used, bump VERSION")
            commit = git("rev-parse", tags[0], cwd=stage).decode().strip()
            if (
                not bases
                or commit
                not in git("rev-list", "public/main", cwd=stage).decode().split()
            ):
                raise ValueError("unverified release tag")
        else:
            env = dict(
                os.environ,
                GIT_AUTHOR_NAME="Learning Coach",
                GIT_AUTHOR_EMAIL="build@learning-coach.invalid",
                GIT_COMMITTER_NAME="Learning Coach",
                GIT_COMMITTER_EMAIL="build@learning-coach.invalid",
            )
            commit = (
                subprocess.check_output(
                    ["git", "commit-tree", tree, *parents, "-m", "Release " + version],
                    env=env,
                    cwd=stage,
                )
                .decode()
                .strip()
            )
            check_metadata(commit, stage)
            git(
                "push",
                "-q",
                "--atomic",
                "public",
                commit + ":refs/heads/main",
                commit + ":refs/tags/v" + version,
                cwd=stage,
            )
        # Re-archive the clean commit so the archive comment cannot point to a private commit.
        git(
            "archive",
            "--format=tar.gz",
            "--prefix=" + prefix + "/",
            "-o",
            str(tar),
            commit,
            cwd=stage,
        )
        data = tar.read_bytes()
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_bytes(data)
        return {
            "commit": commit,
            "tree": tree,
            "sha256": hashlib.sha256(data).hexdigest(),
        }


def github(endpoint):
    return json.loads(
        subprocess.run(
            ["gh", "api", "--hostname", "github.com", endpoint],
            capture_output=True,
            timeout=30,
            check=True,
        ).stdout
    )


def public_target():
    target = os.environ.get("COACH_PUBLIC_URL", "")
    match = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9_-]+)\.git", target
    )
    if not match or not os.environ.get("COACH_PUBLIC_ID", "").isdigit():
        raise ValueError("explicit public repository URL and identity required")
    repo = match[1]
    account = github("user")
    info = github("repos/" + repo)
    if (
        info.get("full_name") != repo
        or info.get("id") != int(os.environ["COACH_PUBLIC_ID"])
        or info.get("owner", {}).get("login") != account["login"]
        or info.get("private") is not False
        or info.get("visibility") != "public"
        or info.get("archived") is not False
        or info.get("fork") is not False
        or info.get("default_branch") != "main"
        or info.get("permissions", {}).get("push") is not True
    ):
        raise ValueError("unexpected public repository or account")
    return target


def publish(history, version, commit, major=False):
    tag = "refs/tags/v" + version
    if (
        git("rev-parse", "refs/heads/main", cwd=history).decode().strip() != commit
        or git("rev-parse", tag, cwd=history).decode().strip() != commit
    ):
        raise ValueError("only publish the newest verified build")
    target = public_target()
    if git("ls-remote", "--get-url", target, cwd=history).decode().strip() != target:
        raise ValueError("unexpected remote URL rewrite")

    def remote():
        lines = (
            git(
                "ls-remote",
                "--refs",
                target,
                "refs/heads/*",
                "refs/tags/*",
                cwd=history,
            )
            .decode()
            .splitlines()
        )
        return {ref: oid for oid, ref in (line.split() for line in lines)}

    refs = remote()
    commits = set(git("rev-list", "main", cwd=history).decode().split())
    if (
        refs
        and refs.get("refs/heads/main") not in commits
        or tag in refs
        and refs[tag] != commit
    ):
        raise ValueError("remote has a different history or release")
    if refs.get("refs/heads/main") == refs.get(tag) == commit:
        return "verified"
    last = refs.get("refs/heads/main")
    previous = (
        git("log", "-1", "--format=%s", last, cwd=history).decode().strip()
        if last
        else ""
    )
    if (
        major or not previous.startswith("Release " + version.split(".")[0] + ".")
    ) and os.environ.get("COACH_RELEASE_NOTICE") != version:
        raise ValueError("notify the owner before initial or major publication")
    git(
        "push",
        "--atomic",
        target,
        commit + ":refs/heads/main",
        commit + ":refs/tags/v" + version,
        cwd=history,
    )
    refs = remote()
    if (
        public_target() != target
        or refs.get("refs/heads/main") != commit
        or refs.get(tag) != commit
    ):
        raise ValueError("delivery uncertain, inspect remote references before retry")
    return "verified"


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--publish", action="store_true")
    cli.add_argument(
        "--major", action="store_true", help="require prior notice for major changes"
    )
    args = cli.parse_args()
    subprocess.run(["sh", "scripts/verify.sh"], check=True)
    version = Path("VERSION").read_text().strip()
    history = Path("dist/public-history.git").resolve()
    history.parent.mkdir(parents=True, exist_ok=True)
    from scripts.package_runtime import artifacts

    archive = Path("dist", version + ".tar.gz")
    result = candidate(version, history, archive)
    result["artifacts"] = artifacts(archive)
    print(result)
    if args.publish:
        print(publish(history, version, result["commit"], args.major))
