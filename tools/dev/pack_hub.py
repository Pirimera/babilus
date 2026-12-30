"""Review and install Apache-2.0 task packages offline, without activating them."""

import argparse
import hashlib
import json
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lib import capability_packs as packs
from tools.lib import pack_reviews as reviews


def attribution(root: Path) -> Mapping[str, str]:
    """Recognize the project's license by its text, never by a package claim."""
    result = {}
    for name in ("LICENSE", "NOTICE"):
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise packs.PackError(f"missing or unsafe {name}")
        with path.open("rb") as source:
            raw = source.read(packs.MAX_BYTES + 1)
        if len(raw) > packs.MAX_BYTES or b"\0" in raw or not raw.strip():
            raise packs.PackError(f"invalid {name}")
        result[name] = raw.decode("utf-8").replace("\r\n", "\n")
    if result["LICENSE"] != (packs.ROOT / "LICENSE").read_text(encoding="utf-8"):
        raise packs.PackError("unsupported license text")
    return MappingProxyType(result)


@dataclass(frozen=True, repr=False)
class Contribution:
    pack: packs.EvidencePack
    files: Mapping[str, str]
    notices: Mapping[str, str]
    home: str

    @property
    def bundle_sha256(self) -> str:
        digest = hashlib.sha256(bytes.fromhex(self.pack.digest))
        for name in ("LICENSE", "NOTICE"):
            digest.update(hashlib.sha256(self.notices[name].encode()).digest())
        return digest.hexdigest()

    def metadata(self) -> dict[str, object]:
        return {
            "capability_id": self.pack.capability_id,
            "version": self.pack.version,
            "license": "Apache-2.0",
            "locales": sorted(self.pack.prompts),
            "sha256": self.pack.digest,
            "bundle_sha256": self.bundle_sha256,
        }


def catalog(root: Path) -> dict[str, Contribution]:
    if root.is_symlink() or not root.is_dir():
        raise packs.PackError("invalid Hub source")
    notices = attribution(root)
    entries = {}
    for folder in packs.repository_packs(root):
        pack, files = packs.load_snapshot(folder)
        home = packs.pack_home(folder, pack.capability_id, pack.version)
        if folder != root / "capabilities" / home:
            raise packs.PackError("pack path does not match the manifest")
        key = f"{pack.capability_id}@{pack.version}"
        if key in entries:
            raise packs.PackError("duplicate capability version")
        entries[key] = Contribution(pack, files, notices, home)
    if not entries:
        raise packs.PackError("no packs found")
    return dict(sorted(entries.items()))


def selected(root: Path, key: str, expected: str) -> Contribution:
    item = catalog(root).get(key)
    if item is None:
        raise packs.PackError("unknown capability version")
    if item.bundle_sha256 != expected:
        raise packs.PackError("bundle digest mismatch")
    return item


def _read_copy(directory: Path, key: str, expected: str) -> Contribution:
    entries = catalog(directory)
    item = entries.get(key)
    if len(entries) != 1 or item is None or item.bundle_sha256 != expected:
        raise packs.PackError("package copy does not match submission")
    area = directory / "capabilities"
    if {p.name for p in directory.iterdir()} != {
        "LICENSE",
        "NOTICE",
        "capabilities",
    } or {p.name for p in area.iterdir()} != {item.home.split("/")[0]}:
        raise packs.PackError("unexpected files in package copy")
    return item


def _publish(
    root: Path, item: Contribution, destination: Path, contributor: str | None = None
) -> None:
    """Stage one snapshot, optionally opening a recipient-owned review."""
    if destination.is_symlink() or destination.exists():
        raise packs.PackError("destination already exists")
    target = destination.resolve()
    if target.is_relative_to(packs.ROOT) or target.is_relative_to(root.resolve()):
        raise packs.PackError("destination must be outside the checkout and source")
    # Write fixed data paths from the same snapshot we reviewed. No copytree,
    # archive extraction, user-supplied modes or files discovered after validation.
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        outer = Path(tmp) / "package"
        staged = outer if contributor is None else outer / "bundle"
        folder = staged / "capabilities" / item.home
        folder.mkdir(parents=True)
        for name, text in item.notices.items():
            (staged / name).write_bytes(text.encode())
        for name, text in item.files.items():
            path = folder / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(text.encode())
        _read_copy(
            staged, f"{item.pack.capability_id}@{item.pack.version}", item.bundle_sha256
        )
        if contributor is not None:
            reviews.start(outer, item.metadata(), contributor)
        if target.exists() or target.is_symlink():
            raise packs.PackError("destination already exists")
        outer.rename(target)


def submit(
    root: Path, key: str, expected: str, directory: Path, contributor: str
) -> Contribution:
    item = selected(root, key, expected)
    _publish(root, item, directory, contributor)
    return item


def candidate(directory: Path, key: str, expected: str) -> Contribution:
    if directory.is_symlink() or not directory.is_dir():
        raise packs.PackError("invalid review directory")
    return _read_copy(directory / "bundle", key, expected)


def install(
    root: Path,
    key: str,
    expected: str,
    destination: Path,
    review_dir: Path | None = None,
) -> Contribution:
    """External sources require matching decisions from the recipient."""
    item = selected(root, key, expected)
    if review_dir is None:
        if root.resolve() != packs.ROOT:
            raise packs.PackError("external installation requires --review-dir")
    else:
        if review_dir.resolve().is_relative_to(root.resolve()):
            raise packs.PackError("review records must be outside the source")
        if destination.resolve().is_relative_to(review_dir.resolve()):
            raise packs.PackError("destination must be outside the review directory")
        candidate(review_dir, key, expected)
        reviews.verify(review_dir, item.metadata())
    _publish(root, item, destination)
    return item


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser(
        "catalog", help="check every package and show its digests"
    )
    intake = commands.add_parser(
        "submit", help="open a fresh local review of one bundle"
    )
    review = commands.add_parser("review", help="record one review decision")
    verify = commands.add_parser(
        "verify", help="verify both decisions and optionally an installation"
    )
    copy = commands.add_parser(
        "install", help="copy a reviewed package for offline use"
    )
    for command in (listing, intake, copy):
        command.add_argument(
            "--source",
            type=Path,
            default=packs.ROOT,
            required=command is intake,
            help="checkout or shared package directory",
        )
    for command in (intake, review, verify, copy):
        command.add_argument("package", help="exact capability_id@version")
        command.add_argument(
            "--bundle-sha256", required=True, help="reviewed bundle digest"
        )
        command.add_argument(
            "--review-dir",
            type=Path,
            required=command is not copy,
            help="recipient-owned review directory, required for external packages",
        )
    intake.add_argument("--contributor", required=True)
    review.add_argument("--role", choices=reviews.ROLES, required=True)
    review.add_argument("--reviewer", required=True)
    review.add_argument("--decision", choices=reviews.OUTCOMES, required=True)
    review.add_argument("--reason", required=True, help="short non-sensitive reason")
    verify.add_argument(
        "--installed", type=Path, help="also compare an installed directory"
    )
    copy.add_argument(
        "--into", type=Path, required=True, help="new directory with an existing parent"
    )
    args = parser.parse_args()
    try:
        if args.command == "catalog":
            result = [entry.metadata() for entry in catalog(args.source).values()]
        elif args.command == "submit":
            item = submit(
                args.source,
                args.package,
                args.bundle_sha256,
                args.review_dir,
                args.contributor,
            )
            result = [item.metadata()]
        elif args.command in {"review", "verify"}:
            item = candidate(args.review_dir, args.package, args.bundle_sha256)
            if args.command == "review":
                reviews.decide(
                    args.review_dir,
                    item.metadata(),
                    args.role,
                    args.reviewer,
                    args.decision,
                    args.reason,
                )
                result = [
                    {**item.metadata(), "role": args.role, "decision": args.decision}
                ]
            else:
                decisions = reviews.verify(args.review_dir, item.metadata())
                report = {**item.metadata(), **decisions}
                if args.installed is not None:
                    if args.installed.resolve().is_relative_to(
                        args.review_dir.resolve()
                    ):
                        raise packs.PackError(
                            "installation must be outside the review directory"
                        )
                    _read_copy(args.installed, args.package, args.bundle_sha256)
                    report["installed"] = "verified"
                result = [report]
        else:
            result = [
                install(
                    args.source,
                    args.package,
                    args.bundle_sha256,
                    args.into,
                    args.review_dir,
                ).metadata()
            ]
    except packs.PackError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, UnicodeError):
        print("cannot read or install Hub package", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
