"""Trusted bootstrap for signed Linux releases. Provision separately from the artifact."""

import argparse
import importlib
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--signers",
        required=True,
        type=Path,
        help="Trusted OpenSSH allowed_signers file",
    )
    parser.add_argument("--revision", required=True, help="Approved full source commit")
    parser.add_argument("--package", type=Path, default=Path("babilus.pyz"))
    parser.add_argument(
        "--previous", type=Path, help="Known good signed package for the rollout"
    )
    parser.add_argument("--from-revision", help="Approved previous revision")
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="info, offline-info, export-images, import-images, check-gpu, qualify-gpu, install, stage, activate, rollback or accept",
    )
    args = parser.parse_args()
    if not sys.flags.isolated:
        parser.error("Run with python3 -I")
    transition = args.command[:1] in (["activate"], ["rollback"], ["accept"])
    if transition != bool(args.previous) or transition != bool(args.from_revision):
        parser.error(
            "Specify --previous and --from-revision only for activate, rollback and accept"
        )
    # Import only the private snapshot that passed verification. Neither the package
    # directory nor a Python file next to the bootstrap belongs on the import path.
    with tempfile.TemporaryDirectory() as tmp:

        def snapshot(source: Path, revision: str) -> Path:
            if not re.fullmatch("[0-9a-f]{40}", revision):
                parser.error("Expected the approved full revision")
            package = Path(tmp) / (revision + ".pyz")
            data = source.read_bytes()
            signature = source.with_name(source.name + ".sig")
            subprocess.run(
                [
                    "ssh-keygen",
                    "-Y",
                    "verify",
                    "-f",
                    args.signers.resolve(strict=True),
                    "-I",
                    "babilus-release",
                    "-n",
                    "babilus-release-v1",
                    "-s",
                    signature.resolve(strict=True),
                ],
                input=data,
                capture_output=True,
                check=True,
                timeout=30,
            )
            package.write_bytes(data)
            with zipfile.ZipFile(package) as archive:
                if archive.read(".release-source") != (revision + "\n").encode():
                    parser.error("Signed release differs from the approved revision")
            return package

        try:
            package = snapshot(args.package, args.revision)
            if transition and args.revision == args.from_revision:
                parser.error("A transition requires different revisions")
            prior = snapshot(args.previous, args.from_revision) if transition else None
        except (OSError, subprocess.SubprocessError, zipfile.BadZipFile, KeyError):
            parser.error("Cannot verify package signature or read signed release")
        sys.path.insert(0, str(package))
        installer = importlib.import_module("tools.lib.portable")
        return int(installer.main(package, args.command, prior))


if __name__ == "__main__":
    raise SystemExit(main())
