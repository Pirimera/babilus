"""Prepare or score an editor's independent review of a synthetic brief case."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

from tools.lib.capability_packs import EVIDENCE, ROOT, load_pack, strict_json
from tools.lib.runtime_packs import PINNED

VERDICTS = (
    "supported",
    "unsupported_claim",
    "invented_quote",
    "wrong_source_version",
    "superseded_fact",
)


def template(
    case_id: str, output: object, name: str = "publishing.brief"
) -> dict[str, Any]:
    if name not in {key[0] for key in PINNED}:
        raise ValueError("unknown evidence pack")
    pack = load_pack(ROOT / "capabilities" / name.replace(".", "/"))
    if PINNED.get((pack.capability_id, pack.version)) != pack.digest:
        raise ValueError("unreviewed revision")
    if pack.behavior != EVIDENCE:
        raise ValueError("this review form covers source-cited packs only")
    case = pack.evaluation_case(case_id)
    if not isinstance(output, dict) or not Draft202012Validator(
        pack.schema("output")
    ).is_valid(output):
        raise ValueError("invalid output")
    refs = {source["ref"] for source in case["sources"]}
    if any(not set(item["evidence"]) <= refs for item in output["items"]):
        raise ValueError("invalid citation")
    encoded = json.dumps(
        output, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()
    return {
        "case_id": case_id,
        "pack_sha256": pack.digest,
        "output_sha256": hashlib.sha256(encoded).hexdigest(),
        "claims": {str(i): None for i in range(1, len(output["items"]) + 1)},
        "status_correct": None,
        "missing_correct": None,
    }


def score(form: dict[str, Any], review: object) -> dict[str, Any]:
    """Reject incomplete judgments and reviews bound to another output or case."""
    if (
        not isinstance(review, dict)
        or review.keys() != form.keys()
        or any(
            review[key] != form[key]
            for key in ("case_id", "pack_sha256", "output_sha256")
        )
    ):
        raise ValueError("review mismatch")
    claims = review["claims"]
    if (
        not isinstance(claims, dict)
        or claims.keys() != form["claims"].keys()
        or any(v not in VERDICTS for v in claims.values())
        or not isinstance(review["status_correct"], bool)
        or not isinstance(review["missing_correct"], bool)
    ):
        raise ValueError("incomplete review")
    critical = {key: v for key, v in claims.items() if v != "supported"}
    return {
        **review,
        "supported_claims": len(claims) - len(critical),
        "critical_failures": critical,
        "blocked": bool(critical)
        or not review["status_correct"]
        or not review["missing_correct"],
    }


def read(path: Path) -> object:
    with path.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("oversized document")
    return strict_json(data.decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_id")
    parser.add_argument(
        "output", type=Path, help="Candidate output object for the selected case"
    )
    parser.add_argument(
        "--review",
        type=Path,
        help="Completed form with one verdict per claim: " + ", ".join(VERDICTS),
    )
    args = parser.parse_args()
    try:
        form = template(args.case_id, read(args.output))
        result = score(form, read(args.review)) if args.review else form
    except (ValueError, OSError, RecursionError):
        print(
            "Invalid case, output, or review. Check the pinned pack, citations and all judgments.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, indent=2))
    return int(result.get("blocked", False))


if __name__ == "__main__":
    raise SystemExit(main())
