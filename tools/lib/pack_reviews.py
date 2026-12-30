"""Local review records, kept by the recipient and never imported from a pack."""

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tools.lib.capability_packs import PackError, strict_json

ROLES = ("technical", "domain")
OUTCOMES = ("approve", "reject")
MAX_RECORD = 8192


def _identity(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9_.-]{0,63}", value
    ):
        raise PackError("use a lowercase review identity")
    return value


def _write(path: Path, fields: dict[str, object]) -> None:
    fields["created_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    # Exclusive creation makes a decision final for this submission. A partial
    # or malformed record blocks verification until a fresh review is opened.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(fields, stream, indent=2, sort_keys=True, ensure_ascii=False)
        stream.write("\n")


def _read(path: Path, keys: set[str]) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise PackError("missing or unsafe review record")
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_RECORD + 1)
        if len(data) > MAX_RECORD:
            raise ValueError
        record = strict_json(data.decode("utf-8"))
        if not isinstance(record, dict) or set(record) != keys | {"created_at"}:
            raise ValueError
        if datetime.fromisoformat(record["created_at"]).tzinfo != UTC:
            raise ValueError
        return record
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise PackError("invalid review record") from None


def start(directory: Path, package: dict[str, object], contributor: str) -> None:
    _write(
        directory / "submission.json",
        {
            "submission": uuid.uuid4().hex,
            "contributor": _identity(contributor),
            "package": package,
        },
    )


def _validate(
    decision: dict[str, Any], role: str, digest: str, participants: set[str]
) -> None:
    if decision["role"] != role or decision["submission_sha256"] != digest:
        raise PackError("decision does not match this submission and role")
    reviewer = _identity(decision["reviewer"])
    if reviewer in participants:
        raise PackError("contributor and reviewers must be distinct")
    reason = decision["reason"]
    if (
        decision["decision"] not in OUTCOMES
        or not isinstance(reason, str)
        or not reason.strip()
        or not reason.isprintable()
        or len(reason) > 320
    ):
        raise PackError("invalid decision or review reason")
    participants.add(reviewer)


def _load(
    directory: Path, package: dict[str, object]
) -> tuple[str, set[str], dict[str, str]]:
    record = _read(
        directory / "submission.json", {"submission", "contributor", "package"}
    )
    if record["package"] != package or not re.fullmatch(
        "[a-f0-9]{32}", str(record["submission"])
    ):
        raise PackError("package does not match this submission")
    digest = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
    participants = {_identity(record["contributor"])}
    outcomes = {}
    for role in ROLES:
        path = directory / f"{role}.json"
        if not path.exists() and not path.is_symlink():
            continue
        decision = _read(
            path, {"submission_sha256", "role", "reviewer", "decision", "reason"}
        )
        _validate(decision, role, digest, participants)
        outcomes[role] = decision["decision"]
    return digest, participants, outcomes


def decide(
    directory: Path,
    package: dict[str, object],
    role: str,
    reviewer: str,
    decision: str,
    reason: str,
) -> None:
    digest, participants, outcomes = _load(directory, package)
    if role not in ROLES or role in outcomes or "reject" in outcomes.values():
        raise PackError("review closed for this role or submission")
    fields: dict[str, object] = {
        "submission_sha256": digest,
        "role": role,
        "reviewer": reviewer,
        "decision": decision,
        "reason": reason,
    }
    _validate(fields, role, digest, participants)
    _write(directory / f"{role}.json", fields)


def verify(directory: Path, package: dict[str, object]) -> dict[str, str]:
    digest, _, outcomes = _load(directory, package)
    if "reject" in outcomes.values():
        raise PackError("submission rejected")
    if len(outcomes) != len(ROLES):
        raise PackError("both technical and domain approvals are required")
    return {"submission_sha256": digest, **outcomes}
