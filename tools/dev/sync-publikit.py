"""Copy the Publikit packages the console uses from a source checkout, or verify the copy."""

import argparse
import hashlib
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "packages" / "publikit"
PACKAGES = ("ui", "hooks", "utils")
SHARED = ("tsconfig.base.json",)
# Leave out upstream guides and change logs. They describe another repository.
CONTENT = re.compile(
    r"(src|__tests__)/.+|LICENSE|package\.json|tsconfig\.json"
    r"|(tsup|vitest)\.config\.ts|vitest\.setup\.ts"
)
GENERATED = {"node_modules", "dist", "coverage"}
MANIFEST = "UPSTREAM.sha256"
LOCAL = {MANIFEST, "README.md"}


def selected(path: str) -> bool:
    package, _, rest = path.partition("/")
    return path in SHARED or (
        package in PACKAGES and CONTENT.fullmatch(rest) is not None
    )


def git(source: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(source), *args], check=True, capture_output=True
    ).stdout


def upstream(source: Path, prefix: str, revision: str) -> tuple[str, dict[str, bytes]]:
    """Read committed files only, so local edits in the source never leak in."""
    commit = git(source, "rev-parse", "--verify", revision + "^{commit}")
    commit_id = commit.decode().strip()
    files = {}
    tree = git(source, "ls-tree", "-rz", "--full-tree", commit_id, "--", prefix + "/")
    for item in tree.split(b"\0"):
        if not item:
            continue
        header, name = item.split(b"\t", 1)
        path = name.decode().removeprefix(prefix + "/")
        if not selected(path):
            continue
        mode, _, oid = header.decode().split()
        if mode not in ("100644", "100755"):
            raise SystemExit(f"Refusing a link or submodule: {path}")
        files[path] = git(source, "cat-file", "blob", oid)
    for required in (
        *SHARED,
        *(f"{p}/{f}" for p in PACKAGES for f in ("package.json", "LICENSE")),
    ):
        if required not in files:
            raise SystemExit(f"Missing upstream file: {required}")
    return commit_id, files


def render(commit: str, files: dict[str, bytes]) -> str:
    rows = [f"{hashlib.sha256(files[p]).hexdigest()}  {p}" for p in sorted(files)]
    return "\n".join([f"# upstream commit {commit}", *rows]) + "\n"


def current(target: Path) -> dict[str, bytes]:
    return {
        path.relative_to(target).as_posix(): path.read_bytes()
        for path in target.rglob("*")
        if path.is_file()
        and not GENERATED & set(path.relative_to(target).parts)
        and path.relative_to(target).as_posix() not in LOCAL
    }


def check(target: Path) -> list[str]:
    lines = (target / MANIFEST).read_text(encoding="utf-8").splitlines()
    if not re.fullmatch(r"# upstream commit [0-9a-f]{40}", lines[0]):
        return [MANIFEST]
    expected = {path: digest for digest, path in (x.split("  ", 1) for x in lines[1:])}
    actual = {p: hashlib.sha256(d).hexdigest() for p, d in current(target).items()}
    return sorted(
        p for p in expected.keys() | actual.keys() if expected.get(p) != actual.get(p)
    )


def copy(target: Path, commit: str, files: dict[str, bytes]) -> None:
    target.mkdir(parents=True, exist_ok=True)
    if (target / MANIFEST).exists() and (changed := check(target)):
        raise SystemExit("Local changes would be lost:\n" + "\n".join(changed))
    for package in PACKAGES:
        for name in ("src", "__tests__"):
            shutil.rmtree(target / package / name, ignore_errors=True)
    for path in current(target).keys() - files.keys():
        (target / path).unlink()
    for path, data in files.items():
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        (target / path).write_bytes(data)
    (target / MANIFEST).write_text(
        render(commit, files), encoding="utf-8", newline="\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="Fail if the copy changed")
    action.add_argument("--from", dest="source", type=Path, help="Source Git checkout")
    parser.add_argument("--prefix", default="packages/publikit")
    parser.add_argument("--revision", default="HEAD")
    args = parser.parse_args()
    if args.source:
        commit, files = upstream(args.source, args.prefix.strip("/"), args.revision)
        copy(TARGET, commit, files)
        print(f"Copied {len(files)} files from {commit}. Run bun install next.")
    elif changed := check(TARGET):
        raise SystemExit(
            "Differs from the recorded upstream copy:\n" + "\n".join(changed)
        )
    else:
        print("Publikit copy matches its manifest")


if __name__ == "__main__":
    main()
