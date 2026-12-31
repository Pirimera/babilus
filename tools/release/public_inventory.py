"""Inventory the committed source tree. Never build or publish a release."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = "config/models/registry.yaml"
LOCKS = ("uv.lock", "Cargo.lock")
# Only the reviewed ImageMath fix may come from outside PyPI until Pillow 13.1.0.
PILLOW_FIX = "https://github.com/python-pillow/Pillow/archive/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08.tar.gz"
PILLOW_HASH = "sha256:df52016021bf423b62e56a09d5feb303d3ff429c320df4b2dbe7dff6bff25e05"
# Pin the reviewed examples independently of the installer contents.
PACKS = {
    "capabilities/finance/invoice_match": "21f20062f44864ac7840756ed1dc62fb9729e552ccc873bc6381567186c156ad",
    "capabilities/hr/policy_answer": "97ded0b8a624bb4eede8c15a486669e73a1ab0a670c92e5bf7fa789b6b39e8df",
    "capabilities/legal/clauses": "819a30cea474cdb971f2ae3ed7854357df0ec073cef7498000e541ce4c8df75c",
    "capabilities/marketing/claim_check": "3c5478ba64a47de2c1668270ea736d083b4b0c14cdc543bb0b179f697252ca80",
    "capabilities/publishing/brief": "b74aa864b6f598ed098dd88dcc11624cf5de5e621888a5f9aaa274930f2e963e",
    "capabilities/publishing/proofread": "afa96b36d51c738193f4655bdb823c5c90688b1ea0020202017901c2d82ca43d",
    "capabilities/publishing/proofread-0.2.0": "3fb22bfaaf2df47d7509a50b7e877aa8d92bf8a35d5356e00463adc09806b404",
    "capabilities/sales/follow_up": "feb501eb31fc2dc1df1e23454f8b25bb1f23c001d46202cab65088cdfcc3ab52",
}
PACK_FILES = (
    "README.md",
    "CHANGELOG.md",
    "capability.yaml",
    "eval/cases.jsonl",
    "eval/rubric.md",
    "examples/input.json",
    "examples/output.json",
    "prompts/en.md",
    "prompts/tr.md",
    "schemas/input.json",
    "schemas/output.json",
)
# Preserve the supplied kit byte for byte. It is not part of the offline example manifest.
BRAND_DIGEST = "62430127f9490ef5c1213be17b8e8e8b4958fe8dffab79c1530d23b251459438"
BRAND_FILES = frozenset(
    f"brand/{folder}/babilus-{stem}-{color}{size}.{extension}"
    for folder, stem in (
        ("1-logotype", "logotype"),
        ("2-amblem-logotype", "amblem-logotype-yatay"),
        ("2-amblem-logotype", "amblem-logotype-dikey"),
        ("3-ikon", "ikon"),
    )
    for color in ("beyaz", "renkli", "siyah")
    for size in (("",) if stem.endswith("dikey") else ("", "-kucuk-boy"))
    for extension in ("pdf", "png", "svg")
) | {
    "brand/4-uygulama-ikonu/favicon-16.png",
    "brand/4-uygulama-ikonu/favicon-32.png",
    "brand/4-uygulama-ikonu/favicon-48.png",
    "brand/4-uygulama-ikonu/favicon.ico",
    "brand/4-uygulama-ikonu/favicon.svg",
    "brand/4-uygulama-ikonu/uygulama-ikonu-1024.png",
    "brand/4-uygulama-ikonu/uygulama-ikonu-180.png",
    "brand/4-uygulama-ikonu/uygulama-ikonu-192.png",
    "brand/4-uygulama-ikonu/uygulama-ikonu-512.png",
    "brand/4-uygulama-ikonu/uygulama-ikonu-koyu-1024.png",
    "brand/4-uygulama-ikonu/uygulama-ikonu-koyu.svg",
    "brand/4-uygulama-ikonu/uygulama-ikonu.svg",
    "brand/5-baski-sablonlari/antetli-kagit-a4.pdf",
    "brand/5-baski-sablonlari/kartvizit-logotype.pdf",
    "brand/5-baski-sablonlari/kartvizit-secenek-amblemli.pdf",
    "brand/5-baski-sablonlari/kartvizit-secenek-koyu-arka-yuz.pdf",
    "brand/5-baski-sablonlari/zarf-220x110.pdf",
    "brand/6-dijital/babilus-renkler.css",
    "brand/6-dijital/babilus-renkler.json",
    "brand/6-dijital/e-posta-imzasi.html",
    "brand/6-dijital/imza-logotype.png",
    "brand/babilus-kurumsal-kimlik-kilavuzu.pdf",
}
READERS = ("examples/python/read_example.py", "examples/typescript/read-example.mts")
READER_DIGEST = "fa9f6ff5e9aa770284009130e0f921abbe456b2b0af1a7f16c7345e6d29d9607"
GROUPS = {
    key: (tuple(f"{key}/{file}" for file in PACK_FILES), digest)
    for key, digest in PACKS.items()
} | {"readers": (READERS, READER_DIGEST)}
REVIEW = frozenset(path for paths, _ in GROUPS.values() for path in paths)


@dataclass(frozen=True)
class Entry:
    mode: str
    oid: str
    size: int


def git(root: Path, *args: str, data: bytes = b"") -> bytes:
    return subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=root,
        input=data,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        capture_output=True,
        check=True,
    ).stdout


def snapshot(root: Path) -> tuple[str, dict[str, Entry]]:
    revision = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    tree = git(root, "ls-tree", "--full-tree", "-rlz", revision)
    entries = {}
    for item in tree.split(b"\0"):
        if item:
            header, path = item.split(b"\t", 1)
            mode, _, oid, size = header.decode().split()
            entries[path.decode()] = Entry(mode, oid, -1 if size == "-" else int(size))
    return revision, entries


def read_blobs(root: Path, entries: dict[str, Entry]) -> dict[str, bytes]:
    # Only read known metadata and explicitly listed samples. A link, a
    # submodule or an executable cannot masquerade as a regular input.
    requested = {}
    for name in sorted(REVIEW | BRAND_FILES | {REGISTRY, *LOCKS, "LICENSE", "NOTICE"}):
        entry = entries.get(name)
        limit = (
            8 << 20 if name in LOCKS else 2 << 20 if name in BRAND_FILES else 1 << 20
        )
        if entry and entry.mode == "100644" and 0 <= entry.size <= limit:
            requested[name] = entry
    query = "".join(entry.oid + "\n" for entry in requested.values()).encode()
    response = io.BytesIO(git(root, "cat-file", "--batch", data=query))
    result = {}
    for name, entry in requested.items():
        if response.readline() != f"{entry.oid} blob {entry.size}\n".encode():
            raise ValueError("Invalid Git object")
        result[name] = response.read(entry.size)
        if response.read(1) != b"\n":
            raise ValueError("Truncated Git object")
    return result


def category(path: str, entry: Entry) -> str:
    """Ownership triage only. No directory or filename grants publication rights."""
    if entry.mode not in ("100644", "100755"):
        return "non-regular"
    name = PurePosixPath(path).name
    if (
        path.startswith(("docs/archive/", "reports/", "research_notes/"))
        or name.startswith((".job-keys.env", ".console-keys.env"))
        or name in {"release.env", ".release-source"}
        or (
            path.startswith("config/tenants/")
            and name not in {".gitkeep", "example-tenant.yaml.example"}
        )
        or (name.startswith(".env") and path != ".env.example")
        or name.lower().endswith(
            (".key", ".pem", ".p12", ".bundle", ".dump", ".gguf", ".safetensors")
        )
    ):
        return "private"
    if path in BRAND_FILES and entry.mode == "100644":
        return "data"
    if path in {"LICENSE", "NOTICE", "deny.toml"}:
        return "dependencies"
    if path.startswith(".github/workflows/"):
        return "automation"
    if path.startswith(
        (
            "deploy/",
            "tools/",
            "docs/operations/",
            "docs/deployment/",
            "docs/roadmap/",
            "docs/decisions/",
            "docs/development/",
            "config/tenants/",
            "config/devices/",
            "config/providers/",
            ".agents/",
            ".githooks/",
            ".github/",
        )
    ) or path in {
        # Requires an authenticated client. Keep outside the frozen offline readers.
        "examples/python/report_outcome.py",
        ".env.example",
        ".gitleaksignore",
        ".trivyignore",
        ".gitignore",
        ".dockerignore",
        ".gitattributes",
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        "workers/worker-images.yaml",
    }:
        return "operations"
    if path.startswith("config/models/") or path in (
        "config/models.yaml",
        "workers/face/models.json",
    ):
        return "models"
    if path in {*LOCKS, "bun.lock"} or path.endswith("/THIRD_PARTY.md"):
        return "dependencies"
    if path.startswith(
        (
            "config/voices/",
            "config/prompts/",
            "contracts/test-vectors/",
            "contracts/evaluation-sets/",
            "tests/fixtures/",
        )
    ):
        return "data"
    if path in REVIEW:
        if path in READERS:
            return "code"
        if "/prompts/" in path or "/examples/" in path or path.endswith(".jsonl"):
            return "data"
        return "documentation" if path.endswith(".md") else "code"
    if path.startswith(("capabilities/", "examples/")) and path not in (
        "capabilities/README.md",
        "examples/quickstart/README.md",
        "examples/quickstart/README.en.md",
    ):
        return "unreviewed"
    if path.endswith(".md"):
        return "documentation"
    if path.startswith(("apps/console/", "packages/publikit/")) and (
        name in {"LICENSE", "UPSTREAM.sha256", "public-api.snapshot.txt"}
        or name.endswith((".ts", ".tsx", ".css", ".json", ".html"))
    ):
        return "code"
    if path.startswith(("tests/", "apps/", "packages/", "workers/")):
        if PurePosixPath(path).name in {
            "Dockerfile",
            "entrypoint.sh",
            "Dockerfile.dockerignore",
            ".gitignore",
            "nginx.conf",
            "default.conf.template",
        }:
            return "operations"
        if path.endswith((".py", ".rs", ".toml", ".typed", ".html", ".sh")):
            return "code"
    if path in (
        "pyproject.toml",
        "Cargo.toml",
        "package.json",
        "bunfig.toml",
        "contracts/openapi.yaml",
    ) or path.startswith(("database/", "contracts/schemas/", "config/schemas/")):
        return "code"
    return "unreviewed"


def fingerprint(paths: tuple[str, ...], files: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for path in sorted(paths):
        h.update(path.encode() + b"\0" + hashlib.sha256(files[path]).digest())
    return h.hexdigest()


def models(raw: bytes) -> dict[str, str]:
    """Report declarations only. Neither a license label nor commercial_ok is approval."""
    registry = yaml.safe_load(raw)["registry"]
    result = {}
    for name, spec in registry.items():
        license_id = spec["license"]
        if not all(
            re.fullmatch(r"[a-zA-Z0-9.+_-]{1,80}", value)
            for value in (name, license_id)
        ):
            raise ValueError("Unexpected registry metadata")
        result[name] = license_id
    if not result:
        raise ValueError("Empty registry")
    return result


def dependencies(files: dict[str, bytes]) -> dict[str, list[str]]:
    # Keep versions distinct across targets. Never print index URLs or local paths.
    records: dict[str, list[str]] = {}
    for lock, language in zip(LOCKS, ("python", "rust"), strict=True):
        external: list[str] = []
        workspace: list[str] = []
        for package in tomllib.loads(files[lock].decode())["package"]:
            source = package.get("source")
            if language == "python":
                local = "editable" in source or (
                    source == {"virtual": "tools"}
                    and package["name"] == "babilus-tools"
                )
                external_source = source == {"registry": "https://pypi.org/simple"} or (
                    package["name"] == "pillow"
                    and package["version"] == "13.1.0.dev0"
                    and source == {"url": PILLOW_FIX}
                    and package.get("sdist") == {"hash": PILLOW_HASH}
                    and not package.get("wheels")
                )
            else:
                local = source is None
                external_source = (
                    source == "registry+https://github.com/rust-lang/crates.io-index"
                )
            if local == external_source or not all(
                re.fullmatch(r"[a-zA-Z0-9.+_-]+", package[key])
                for key in ("name", "version")
            ):
                raise ValueError("Unreviewed dependency source or metadata")
            (workspace if local else external).append(
                f"{package['name']}@{package['version']}"
            )
        if not external or not workspace:
            raise ValueError("Incomplete lockfile")
        records[language + "_external"] = sorted(external)
        records[language + "_workspace"] = sorted(workspace)
    return records


def inventory(root: Path) -> dict[str, Any]:
    revision, entries = snapshot(root)
    files = read_blobs(root, entries)
    counts = Counter(category(path, entry) for path, entry in entries.items())
    issues = [key for key in ("non-regular", "unreviewed", "private") if counts[key]]
    if not all(files.get(path) for path in ("LICENSE", "NOTICE")):
        issues.append("attribution")
    if (
        not BRAND_FILES.issubset(files)
        or fingerprint(tuple(BRAND_FILES), files) != BRAND_DIGEST
    ):
        issues.append("brand")
    for key, (paths, expected) in GROUPS.items():
        if not all(p in files for p in paths) or fingerprint(paths, files) != expected:
            issues.append(key)
    preview = (
        []
        if issues
        else [
            {
                "path": path,
                "sha256": hashlib.sha256(files[path]).hexdigest(),
                "category": category(path, entries[path]),
            }
            for path in sorted(REVIEW)
        ]
    )
    return {
        "format": 2,
        "source_commit": revision,
        "tracked": len(entries),
        "categories": dict(counts),
        "dependencies": dependencies(files),
        "declared_model_licenses": models(files[REGISTRY]),
        "review_issues": issues,
        "reviewed_examples": preview,
        "source_review": "blocked" if issues else "ready_for_review",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--details",
        action="store_true",
        help="Include review file hashes and locked package versions",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail on unclassified files or changes to the frozen review set",
    )
    args = parser.parse_args()
    try:
        result = inventory(ROOT)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        subprocess.CalledProcessError,
        yaml.YAMLError,
    ):
        print(
            "Cannot inventory the committed tree. Check Git, lockfiles and model metadata.",
            file=sys.stderr,
        )
        return 1
    if not args.details:
        result["dependencies"] = {k: len(v) for k, v in result["dependencies"].items()}
        result["reviewed_examples"] = len(result["reviewed_examples"])
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return int(args.check and bool(result["review_issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
