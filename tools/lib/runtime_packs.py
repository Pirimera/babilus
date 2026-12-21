"""Compile reviewed data into the shared, synchronous evidence-pack registry."""

import argparse
import json
from pathlib import Path
from typing import Any

import yaml

from tools.lib.capability_packs import ROOT, PackError, load_pack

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
}


def compile_registry(root: Path = ROOT) -> dict[str, Any]:
    spec = yaml.safe_load((root / "contracts/openapi.yaml").read_bytes())
    schemas = spec["components"]["schemas"]
    request = schemas["CapabilityRunRequest"]
    result = {}
    for (name, version), digest in PINNED.items():
        pack = load_pack(root / "capabilities" / name.replace(".", "/"))
        execution = pack.manifest["execution"]
        if (
            (pack.capability_id, pack.version, pack.digest) != (name, version, digest)
            or execution["operation"] != "text.generate"
            or "sync" not in execution["modes"]
            or execution["tools"]
            or execution["requirements"] != ["structured_output"]
            or pack.manifest["controls"]
            != {
                "requires_source_refs": True,
                "external_actions": False,
                "human_review": "required",
                "local_only": True,
            }
        ):
            raise PackError("unapproved pack revision or execution requirements")
        output = pack.schema("output")
        output.pop("$schema", None)
        if output != schemas["EvidenceDraft"]:
            raise PackError("pack output differs from the HTTP contract")
        # Use only the narrower HTTP source limits. No evaluation cases or
        # expected answers belong in the runtime or its model instructions.
        example = request["x-pack-examples"].get(name) or next(
            v for v in request["examples"] if v["version"] == version
        )
        result[f"capability.{name}@{version}"] = {
            "sha256": digest,
            "prompts": dict(pack.prompts),
            "detail": {
                "capability": {
                    "capability_id": name,
                    "version": version,
                    "locales": list(pack.prompts),
                    "modes": ["sync"],
                    "requires_sources": True,
                    "required_input": [],
                },
                "input_schema": schemas["SummaryInput"],
                "output_schema": output,
                "source_schema": schemas["QuoteSource"],
                "max_sources": request["properties"]["sources"]["maxItems"],
                "human_review": "required",
                "limitations": [
                    "Only the configured local model is eligible.",
                    "Exact references identify input versions. A reviewer must check every claim.",
                ],
                "example": example,
            },
        }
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
    print("Runtime evidence pack registry verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
