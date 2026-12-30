"""Compile reviewed pack data into the registry embedded in both Rust services."""

import argparse
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from tools.lib.capability_packs import (
    EVIDENCE,
    GLOSSARY,
    ROOT,
    EvidencePack,
    PackError,
    load_pack,
)

TARGET = ROOT / "contracts/schemas/runtime-packs.v1.json"
# Explicit release selection, independent of discovery or tenant grants.
PINNED = {
    (
        "legal.clauses",
        "0.1.0",
    ): "819a30cea474cdb971f2ae3ed7854357df0ec073cef7498000e541ce4c8df75c",
    (
        "publishing.brief",
        "0.1.0",
    ): "b74aa864b6f598ed098dd88dcc11624cf5de5e621888a5f9aaa274930f2e963e",
    (
        "publishing.proofread",
        "0.1.0",
    ): "afa96b36d51c738193f4655bdb823c5c90688b1ea0020202017901c2d82ca43d",
    (
        "publishing.proofread",
        "0.2.0",
    ): "3fb22bfaaf2df47d7509a50b7e877aa8d92bf8a35d5356e00463adc09806b404",
}
# Versions reviewed for the durable job path. Every other version stays synchronous.
QUEUED = frozenset(
    {("publishing.proofread", "0.1.0"), ("publishing.proofread", "0.2.0")}
)


def _inline(schema: Any, schemas: dict[str, Any]) -> Any:
    """Expand local component references, as the pack reader does for its files."""
    if isinstance(schema, list):
        return [_inline(item, schemas) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        return _inline(schemas[schema["$ref"].rsplit("/", 1)[1]], schemas)
    return {key: _inline(value, schemas) for key, value in schema.items()}


def _evidence(pack: EvidencePack, schemas: dict[str, Any]) -> dict[str, Any]:
    sources = schemas["CapabilityRunRequest"]["properties"]["sources"]
    return {
        "requires_sources": True,
        "input_schema": schemas["SummaryInput"],
        "output_schema": schemas["EvidenceDraft"],
        # Use only the narrower HTTP source limits.
        "source_schema": schemas["QuoteSource"],
        "max_sources": sources["maxItems"],
        "limitations": [
            "Only the configured local model is eligible.",
            "Exact references identify input versions. A reviewer must check every claim.",
        ],
        "request": {"input": {}, "sources": pack.example["sources"]},
    }


def _findings(pack: EvidencePack, schemas: dict[str, Any]) -> dict[str, Any]:
    """Narrow the shared report to the kinds, actions and checks of this pack."""
    rules = pack.manifest["result"]
    expected = _inline(schemas["DocumentInput"], schemas)
    given = pack.schema("input")
    given.pop("$schema", None)
    if given != expected:
        raise PackError("pack input differs from the HTTP contract")
    if rules["behavior"] == GLOSSARY:
        output = deepcopy(_inline(schemas["GlossaryFindingReport"], schemas))
        # The other branch is the terminology finding, which no pack can change.
        fields = output["properties"]["findings"]["items"]["oneOf"][0]["properties"]
        meaning = [
            "The gateway checks terminology with the glossary version named in the report. Without a version this check did not run.",
            "A partial report has an unfinished check. An empty list never proves that the text is free of errors.",
        ]
    else:
        output = deepcopy(_inline(schemas["FindingReport"], schemas))
        checks = output["properties"]["checks"]
        result = checks.pop("additionalProperties")
        del checks["minProperties"]
        checks.update(
            additionalProperties=False,
            required=rules["checks"],
            properties={name: result for name in rules["checks"]},
        )
        fields = output["properties"]["findings"]["items"]["properties"]
        meaning = [
            "An empty list means that the listed checks completed. It does not prove that the text is free of errors.",
        ]
    fields["kind"] = {"enum": rules["kinds"]}
    fields["action"] = {"enum": rules["actions"]}
    fields["spans"]["minItems"] = rules["min_spans"]
    return {
        "requires_sources": False,
        "input_schema": expected,
        "output_schema": output,
        "source_schema": {"not": {}},
        "max_sources": 0,
        "limitations": [
            "Only the configured local model is eligible.",
            "Offsets count Unicode code points from zero in the submitted field. The end is exclusive.",
            *meaning,
        ],
        "request": {"input": pack.example},
    }


def seal(entry: dict[str, Any]) -> dict[str, Any]:
    """Bind the compiled entry. The services refuse an entry edited without this step."""
    canonical = json.dumps(
        entry, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return {"entry_sha256": hashlib.sha256(canonical.encode()).hexdigest(), **entry}


def compile_registry(root: Path = ROOT) -> dict[str, Any]:
    spec = yaml.safe_load((root / "contracts/openapi.yaml").read_bytes())
    schemas = spec["components"]["schemas"]
    result = {}
    for (name, version), digest in sorted(PINNED.items()):
        folder = root / "capabilities" / name.replace(".", "/")
        beside = folder.with_name(f"{folder.name}-{version}")
        pack = load_pack(beside if beside.is_dir() else folder)
        execution = pack.manifest["execution"]
        evidence = pack.behavior == EVIDENCE
        modes = ["sync", "job"] if (name, version) in QUEUED else ["sync"]
        if (
            (pack.capability_id, pack.version, pack.digest) != (name, version, digest)
            or execution["operation"] != "text.generate"
            or not set(modes) <= set(execution["modes"])
            or execution["tools"]
            or execution["requirements"] != ["structured_output"]
            or pack.manifest["controls"]
            != {
                "requires_source_refs": evidence,
                "external_actions": False,
                "human_review": "required",
                "local_only": True,
            }
        ):
            raise PackError("unapproved pack revision or execution requirements")
        # Both functions describe behaviour already reviewed in the Rust runtime.
        detail = (_evidence if evidence else _findings)(pack, schemas)
        behavior = pack.manifest.get("result", {"behavior": EVIDENCE})
        # Only the reviewed editorial brief uses passage selection. The legal
        # and other evidence packs retain their own model response format.
        if (name, version) == ("publishing.brief", "0.1.0"):
            behavior = {"behavior": "extractive_draft"}
            detail["limitations"].append(
                "Claims are selected source passages. Check context and currency."
            )
        request = detail.pop("request")
        output = pack.schema("output")
        output.pop("$schema", None)
        if output != detail["output_schema"]:
            raise PackError("pack output differs from the HTTP contract")
        # No evaluation cases or expected answers belong in the runtime or its
        # model instructions.
        result[f"capability.{name}@{version}"] = seal(
            {
                "sha256": digest,
                "result": behavior,
                "prompts": dict(pack.prompts),
                "detail": {
                    "capability": {
                        "capability_id": name,
                        "version": version,
                        "locales": list(pack.prompts),
                        "modes": modes,
                        "requires_sources": detail.pop("requires_sources"),
                        "required_input": detail["input_schema"].get("required", []),
                    },
                    "input_schema": detail["input_schema"],
                    "output_schema": output,
                    "source_schema": detail["source_schema"],
                    "max_sources": detail["max_sources"],
                    "human_review": "required",
                    "limitations": detail["limitations"],
                    "example": {"version": version, "locale": "tr", **request},
                },
            }
        )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="Update the committed registry after review.",
    )
    args = parser.parse_args()
    document = json.dumps(compile_registry(), ensure_ascii=False, indent=2) + "\n"
    if args.write:
        TARGET.write_text(document, encoding="utf-8", newline="\n")
    elif document != TARGET.read_text(encoding="utf-8"):
        raise PackError("runtime registry differs from the pinned packs")
    print("Runtime pack registry verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
