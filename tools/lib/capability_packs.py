"""Read experimental evidence packs as data. No gateway registration or execution."""

import argparse
import hashlib
import json
import sys
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml
from jsonschema import Draft202012Validator, SchemaError, ValidationError  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Draft202012Validator(
    json.loads((ROOT / "contracts/schemas/evidence-pack.v1.json").read_bytes())
)
FILES = frozenset(
    {
        "README.md",
        "CHANGELOG.md",
        "capability.yaml",
        "prompts/tr.md",
        "prompts/en.md",
        "schemas/input.json",
        "schemas/output.json",
        "examples/input.json",
        "examples/output.json",
        "eval/cases.jsonl",
        "eval/rubric.md",
    }
)
MAX_BYTES = 1024 * 1024
DRAFT = "https://json-schema.org/draft/2020-12/schema"
# Do not run arbitrary package-supplied expressions.
PATTERNS = frozenset(
    {
        r"\S",
        "^[a-zA-Z0-9_.-]+@[1-9][0-9]*$",
        "^[a-zA-Z0-9_.-]+$",
        "^[a-zA-Z0-9_-]+@[1-9][0-9]*/[a-zA-Z0-9_-]+$",
    }
)
EVIDENCE = "evidence_draft"
GLOSSARY = "glossary_findings"


class PackError(ValueError):
    """A safe diagnostic that never includes a parser's copy of package data."""


@dataclass(frozen=True)
class EvidencePack:
    capability_id: str
    version: str
    digest: str
    prompts: Mapping[str, str] = field(repr=False)
    _schemas: Mapping[str, str] = field(repr=False)
    _manifest: str = field(repr=False)
    _cases: str = field(repr=False)
    _example: str = field(repr=False)

    def evaluation_case(self, case_id: str) -> dict[str, Any]:
        """Read from the same validated snapshot as the pack digest."""
        for line in self._cases.splitlines():
            case = json.loads(line)
            if case["case_id"] == case_id:
                return dict(case)
        raise PackError("unknown evaluation case")

    @property
    def manifest(self) -> dict[str, Any]:
        return dict(json.loads(self._manifest))

    @property
    def behavior(self) -> str:
        """The runtime behaviour this pack selects. It cannot define a new one."""
        return str(self.manifest.get("result", {}).get("behavior", EVIDENCE))

    @property
    def example(self) -> dict[str, Any]:
        return dict(json.loads(self._example))

    def prompt(self, locale: str) -> str:
        if locale not in self.prompts:
            raise PackError("unsupported locale")
        return self.prompts[locale]

    def schema(self, kind: str) -> dict[str, Any]:
        """Return an independent, fully resolved input or output schema."""
        return dict(json.loads(self._schemas[kind]))


def _unique(pairs: Iterable[tuple[Hashable, Any]]) -> dict[Hashable, Any]:
    result: dict[Hashable, Any] = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in result:
            raise PackError("duplicate or non-string mapping key")
        result[key] = value
    return result


class _Loader(yaml.SafeLoader):
    def compose_node(self, parent: Any, index: Any) -> yaml.Node | None:
        if self.check_event(yaml.AliasEvent):
            raise PackError("YAML aliases are not supported")
        return super().compose_node(parent, index)

    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[Hashable, Any]:
        return _unique(self.construct_pairs(node, deep=deep))


def strict_json(raw: str) -> Any:
    def reject_constant(_: str) -> None:
        raise PackError("non-finite number")

    return json.loads(raw, object_pairs_hook=_unique, parse_constant=reject_constant)


def _read(folder: Path) -> dict[str, str]:
    """Use only fixed v1 paths. Never follow a link or open an unlisted file."""
    if folder.parent.is_symlink() or folder.is_symlink() or not folder.is_dir():
        raise PackError("invalid pack directory")
    files = {}
    directories = {str(Path(name).parent) for name in FILES}
    for directory in sorted(directories):
        base = folder / directory
        if base.is_symlink() or not base.is_dir():
            raise PackError(f"missing or unsafe directory: {directory}")
        for path in base.iterdir():
            name = path.relative_to(folder).as_posix()
            if name in directories:
                continue
            if name not in FILES or path.is_symlink() or not path.is_file():
                raise PackError("unexpected or unsafe file")
            with path.open("rb") as source:
                raw = source.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES or b"\0" in raw:
                raise PackError(f"invalid size or content: {name}")
            text = raw.decode("utf-8").replace("\r\n", "\n")
            if not text.strip():
                raise PackError(f"empty file: {name}")
            files[name] = text
    if missing := FILES - files.keys():
        raise PackError(f"missing file: {min(missing)}")
    return files


def _digest(home: str, files: dict[str, str]) -> str:
    # Same paths and framing as the committed B04 inventory, independent of checkout.
    prefix = f"capabilities/{home}/"
    digest = hashlib.sha256()
    for name, text in sorted(files.items()):
        digest.update(
            (prefix + name).encode() + b"\0" + hashlib.sha256(text.encode()).digest()
        )
    return digest.hexdigest()


def _resolve(documents: dict[str, Any], name: str) -> dict[str, Any]:
    """Inline standalone local JSON Pointers before any validator sees the schema."""
    remaining = 4096
    text_budget = MAX_BYTES

    def expand(value: Any, current: str, depth: int) -> Any:
        nonlocal remaining, text_budget
        remaining -= 1
        if isinstance(value, str):
            text_budget -= len(value)
        elif isinstance(value, dict):
            text_budget -= sum(map(len, value))
        if remaining < 0 or depth > 40 or text_budget < 0:
            raise PackError("cyclic or oversized schema")
        if isinstance(value, list):
            return [expand(item, current, depth + 1) for item in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            ref = value["$ref"]
            if len(value) != 1 or not isinstance(ref, str):
                raise PackError("expected a standalone schema reference")
            file, _, fragment = ref.partition("#")
            target_file = file or current
            if (
                target_file not in documents
                or not fragment.startswith("/")
                or len(ref) > 512
            ):
                raise PackError("only local schema pointers are supported")
            target = documents[target_file]
            for key in fragment[1:].split("/"):
                key = key.replace("~1", "/").replace("~0", "~")
                if not isinstance(target, dict) or key not in target:
                    raise PackError("unresolved schema pointer")
                target = target[key]
            if not isinstance(target, dict):
                raise PackError("pointer must identify a schema object")
            return expand(target, target_file, depth + 1)
        if any(
            key.startswith("$") and key not in {"$schema", "$defs", "$comment"}
            for key in value
        ):
            raise PackError("unsupported schema keyword")
        if "$schema" in value and (depth or value["$schema"] != DRAFT):
            raise PackError("unsupported schema dialect")
        if "patternProperties" in value or (
            "pattern" in value and value["pattern"] not in PATTERNS
        ):
            raise PackError("unsupported schema pattern")
        return {key: expand(item, current, depth + 1) for key, item in value.items()}

    resolved = expand(documents[name], name, 0)
    if (
        not isinstance(resolved, dict)
        or resolved.get("type") != "object"
        or resolved.get("additionalProperties") is not False
    ):
        raise PackError("expected a closed object schema")
    Draft202012Validator.check_schema(resolved)
    return resolved


def _check_glossary(report: dict[str, Any], glossary: dict[str, Any] | None) -> None:
    """Terminology comes only from the synthetic glossary that the case itself carries."""
    reference = glossary["glossary"] if glossary else None
    entries = {
        f"{reference}/{entry['id']}": (entry["preferred"], entry["reason"])
        for entry in (glossary or {}).get("entries", [])
    }
    if report["glossary"] != reference or any(
        entries.get(finding["source"]) != (finding["preferred"], finding["reason"])
        for finding in report["findings"]
        if finding["kind"] == "terminology"
    ):
        raise PackError("report does not match its glossary")


def _check_findings(
    document: dict[str, Any],
    report: dict[str, Any],
    rules: dict[str, Any],
    glossary: dict[str, Any] | None,
) -> None:
    """Python string indexes are code points, the unit used by the contract."""
    fields = [name for name in ("title", "body") if document.get(name) is not None]
    expected = {name: fields for name in rules["checks"]}
    if rules["behavior"] == GLOSSARY:
        expected["terminology"] = fields if glossary else []
        _check_glossary(report, glossary)
    if report["document_revision"] != document["document_revision"] or expected != {
        name: check["fields"] for name, check in report["checks"].items()
    }:
        raise PackError("report does not match its document or checks")
    for finding in report["findings"]:
        if finding["kind"] != "terminology" and (
            finding["kind"] not in rules["kinds"]
            or finding["action"] not in rules["actions"]
            or len(finding["spans"]) < rules["min_spans"]
        ):
            raise PackError("finding outside the declared result")
        for span in finding["spans"]:
            source = document.get(span["field"]) or ""
            if source[span["start"] : span["end"]] != span["text"]:
                raise PackError("span differs from the document")


def _check_examples(
    files: dict[str, str],
    schemas: dict[str, dict[str, Any]],
    rules: dict[str, Any] | None,
) -> None:
    inputs = Draft202012Validator(schemas["input"])
    outputs = Draft202012Validator(schemas["output"])

    def check(data: Any, expected: Any, glossary: Any = None) -> None:
        inputs.validate(data)
        outputs.validate(expected)
        if rules:
            _check_findings(data, expected, rules, glossary)
            return
        refs = {s["ref"] for s in data["sources"]}
        if len(refs) != len(data["sources"]):
            raise PackError("duplicate source reference")
        for item in expected["items"]:
            if not set(item["evidence"]) <= refs:
                raise PackError("evidence outside input sources")

    cases = [strict_json(line) for line in files["eval/cases.jsonl"].splitlines()]
    given = "input" if rules else "sources"
    keys = {"case_id", given, "expected"}
    if rules and rules["behavior"] == GLOSSARY:
        keys.add("glossary")
    if any(not isinstance(case, dict) or set(case) != keys for case in cases):
        raise PackError("invalid evaluation case")
    check(
        strict_json(files["examples/input.json"]),
        strict_json(files["examples/output.json"]),
        cases[0].get("glossary"),
    )
    seen = set()
    for case in cases:
        key = case["case_id"]
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise PackError("invalid or duplicate case ID")
        seen.add(key)
        check(
            case["input"] if rules else {"sources": case["sources"]},
            case["expected"],
            case.get("glossary"),
        )


def pack_home(folder: Path, capability_id: str, version: str) -> str:
    """The first version uses the task folder. A later one may stay next to it."""
    home = capability_id.replace(".", "/")
    return f"{home}-{version}" if folder.name.endswith(f"-{version}") else home


def load_pack(folder: Path) -> EvidencePack:
    """Validate one snapshot. No paths from the manifest are opened."""
    return load_snapshot(folder)[0]


def load_snapshot(folder: Path) -> tuple[EvidencePack, Mapping[str, str]]:
    """Keep the validated UTF-8 data for callers that need to copy a pack."""
    where = "pack files"
    try:
        files = _read(folder)
        where = "capability.yaml"
        spec = yaml.load(files[where], Loader=_Loader)
        error = next(MANIFEST.iter_errors(spec), None)
        if error:
            # Only report keys from the trusted v1 contract, never YAML values.
            keys = MANIFEST.schema["properties"]
            field_name = (
                error.path[0] if error.path and error.path[0] in keys else "manifest"
            )
            raise PackError(f"invalid capability.yaml {field_name}")
        if type(spec["format_version"]) is not int or any(
            "\n" in spec[key] for key in ("capability_id", "version")
        ):
            raise PackError("invalid format, ID or version")
        home = pack_home(folder, spec["capability_id"], spec["version"])
        if folder.absolute().parent.parent == ROOT / "capabilities" and (
            home != f"{folder.parent.name}/{folder.name}"
        ):
            raise PackError("capability ID does not match repository directory")
        prompts = {locale: files[name] for locale, name in spec["locales"].items()}
        where = "schema"
        documents = {
            f"{kind}.json": strict_json(files[path])
            for kind, path in spec["schemas"].items()
        }
        schemas = {
            kind: _resolve(documents, f"{kind}.json") for kind in spec["schemas"]
        }
        where = "examples or evaluation cases"
        _check_examples(files, schemas, spec.get("result"))
        pack = EvidencePack(
            spec["capability_id"],
            spec["version"],
            _digest(home, files),
            MappingProxyType(prompts),
            MappingProxyType(
                {k: json.dumps(v, allow_nan=False) for k, v in schemas.items()}
            ),
            json.dumps(spec, allow_nan=False),
            files["eval/cases.jsonl"],
            files["examples/input.json"],
        )
        return pack, MappingProxyType(files)
    except PackError:
        raise
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        yaml.YAMLError,
        OverflowError,
        ZeroDivisionError,
        SchemaError,
        ValidationError,
    ):
        raise PackError(f"invalid {where}") from None


def load_catalog(folders: Iterable[Path]) -> Mapping[tuple[str, str], EvidencePack]:
    """Build a new immutable index. A failure never exposes a partial catalog."""
    packs = {}
    for position, folder in enumerate(folders, start=1):
        try:
            pack = load_pack(folder)
        except PackError as error:
            raise PackError(f"pack {position}: {error}") from None
        key = pack.capability_id, pack.version
        if key in packs:
            raise PackError(
                f"duplicate capability: {pack.capability_id}@{pack.version}"
            )
        packs[key] = pack
    if not packs:
        raise PackError("no packs found")
    return MappingProxyType(dict(sorted(packs.items())))


def repository_packs(repository: Path = ROOT) -> list[Path]:
    root = repository / "capabilities"
    if root.is_symlink():
        raise PackError("unsafe package root")
    folders = []
    for area in sorted(root.iterdir()):
        if area.is_symlink():
            raise PackError("unsafe package directory")
        if area.is_dir():
            folders.extend(sorted(area.iterdir()))
    return folders


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "folders",
        nargs="*",
        type=Path,
        help="pack directories (default: repository packs)",
    )
    args = parser.parse_args()
    try:
        catalog = load_catalog(args.folders or repository_packs())
    except (OSError, PackError) as exc:
        print(
            str(exc) if isinstance(exc, PackError) else "cannot read catalog",
            file=sys.stderr,
        )
        return 1
    print(
        json.dumps(
            [
                {
                    "capability_id": p.capability_id,
                    "version": p.version,
                    "locales": sorted(p.prompts),
                    "sha256": p.digest,
                }
                for p in catalog.values()
            ],
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
