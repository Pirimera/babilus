"""Try the present working tree on a DGX without a push, a pull request or published images.

Usage and limits are in docs/development/dgx.md. Needs only Python, Git and SSH.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITES = Path.home() / ".babilus"
REQUIRED = {"host", "stage", "project"}
OPTIONAL = {"folder", "identity"}


class DevError(RuntimeError):
    pass


def read_site(name):
    """The private site file. It stays outside the repository."""
    if not re.fullmatch(r"[a-z][a-z0-9-]*", name):
        raise DevError("Invalid site name")
    path = SITES / f"{name}.json"
    if not path.is_file():
        raise DevError(f"Create {path} first. See docs/development/dgx.md")
    try:
        site = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise DevError(f"{path} is not valid JSON") from None
    if (
        not isinstance(site, dict)
        or not REQUIRED <= site.keys() <= REQUIRED | OPTIONAL
        or not all(isinstance(value, str) and value for value in site.values())
        or site["host"].startswith("-")
    ):
        raise DevError(f"{path} needs {sorted(REQUIRED)} and allows {sorted(OPTIONAL)}")
    return {"folder": "babilus-dev", **site}


def ssh(site, command):
    options = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
    options += ["-o", "ServerAliveInterval=15"]
    if "identity" in site:
        options += ["-i", site["identity"]]
    return ["ssh", *options, site["host"], command]


def remote(site, mode, *, capture=False, **request):
    """Run the device side, which travels with every call. The request holds no secret."""
    request |= {"mode": mode, **{k: site[k] for k in ("stage", "project", "folder")}}
    helper = (Path(__file__).with_name("dgx_remote.py")).read_text(encoding="utf-8")
    call = f"\nraise SystemExit(main(json.loads({json.dumps(json.dumps(request))})))\n"
    done = subprocess.run(
        ssh(site, "python3 -"),
        input=(helper + call).encode(),
        stdout=subprocess.PIPE if capture else None,
        check=False,
    )
    output = (done.stdout or b"").decode(errors="replace").strip()
    if done.returncode:
        if output:
            print(output)
        raise DevError(
            "The device reported an error" if done.returncode == 1 else "SSH failed"
        )
    return output


def git(tree, *args, **options):
    done = subprocess.run(
        ["git", "-C", str(tree), *args], capture_output=True, check=False, **options
    )
    if done.returncode:
        raise DevError(
            f"git {args[0]} failed: {done.stderr.decode(errors='replace')[-400:]}"
        )
    return done.stdout.decode(errors="surrogateescape").strip("\n")


def snapshot(tree):
    """Write commit plus local changes as a Git tree. The index stays untouched."""
    commit = git(tree, "rev-parse", "HEAD")
    index = Path(
        git(tree, "rev-parse", "--path-format=absolute", "--git-path", "index")
    )
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "index"
        if index.exists():
            shutil.copy2(index, copy)
        env = {**os.environ, "GIT_INDEX_FILE": str(copy)}
        # Ignored files such as .env and keys never enter the tree.
        git(tree, "add", "--all", ":/", env=env)
        content = git(tree, "write-tree", env=env)
    files = git(tree, "diff-tree", "-r", "--no-renames", "--name-only", commit, content)
    return commit, content, files.splitlines()


def differences(tree, release, content):
    """Changed paths since the installed release, with their Git object names."""
    try:
        git(tree, "cat-file", "-e", release + "^{commit}")
    except DevError:
        raise DevError(
            f"The installed release {release[:12]} is not in this clone. Run git fetch"
        ) from None
    raw = git(tree, "diff-tree", "-r", "-z", "--no-renames", release, content)
    fields = raw.split("\0")
    changes = []
    for header, path in zip(fields[::2], fields[1::2]):
        _, _, old, new, _ = header.split()
        empty = "0" * 40
        changes.append(
            {
                "path": path,
                "old": None if old == empty else old,
                "new": None if new == empty else new,
            }
        )
    return changes


def send(site, tree, content, folder):
    """Stream the tree without the line ending conversion of a Windows checkout."""
    archive = subprocess.Popen(
        [
            *("git", "-C", str(tree), "-c", "core.autocrlf=false", "-c", "core.eol=lf"),
            *("archive", "--format=tar.gz", content),
        ],
        stdout=subprocess.PIPE,
    )
    # Images copy these file modes. The folder above is private.
    command = f"umask 022 && tar -xzf - -C {shlex.quote(folder)}"
    done = subprocess.run(ssh(site, command), stdin=archive.stdout, check=False)
    archive.stdout.close()
    if archive.wait() or done.returncode:
        raise DevError("The source transfer failed. Nothing changed")


def up(site, tree, migrate):
    started = time.monotonic()
    commit, content, local = snapshot(tree)
    source = commit[:12] + (" with local changes" if local else "")
    print(f"Source: {source}")
    for path in local[:10]:
        print("  Local change:", path)
    if len(local) > 10:
        print(f"  and {len(local) - 10} more")
    run = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    answer = json.loads(remote(site, "prepare", capture=True, run=run).splitlines()[-1])
    changes = differences(tree, answer["commit"], content)
    send(site, tree, content, answer["folder"])
    print(f"Sent in {time.monotonic() - started:.0f} s", flush=True)
    remote(
        site,
        "up",
        run=run,
        source=source,
        tag=commit[:12] + ("-local" if local else ""),
        changes=changes,
        migrate=migrate,
    )
    print(f"Source {source}. Total time {time.monotonic() - started:.0f} s")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--site", default="dgx", help="Name of the private file in ~/.babilus"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    start = modes.add_parser("up", help="Build and start the present working tree")
    start.add_argument("--worktree", type=Path, default=ROOT)
    start.add_argument(
        "--migrate",
        action="store_true",
        help="Copy the database, then apply missing migrations",
    )
    modes.add_parser("status", help="Show what runs. Changes nothing")
    back = modes.add_parser("release", help="Return to the published release")
    back.add_argument(
        "--return-database",
        action="store_true",
        help="Also use the database copy from before a development migration",
    )
    args = parser.parse_args()
    try:
        site = read_site(args.site)
        if args.mode == "up":
            top = git(args.worktree, "rev-parse", "--show-toplevel")
            up(site, Path(top), args.migrate)
        elif args.mode == "status":
            remote(site, "status")
        else:
            started = time.monotonic()
            remote(site, "release", return_database=args.return_database)
            print(f"Total time {time.monotonic() - started:.0f} s")
    except DevError as error:
        print("ERROR:", error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "Stopped here. A started replacement finishes on the device. Check status"
        )
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
