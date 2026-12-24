"""Check model, provider and profile files without starting a service."""

import json

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

from tools.ci.catalog import collect_config_issues
from tools.ci.python_images import ROOT

PROFILES = (
    "cpu-cloud",
    "cpu-remote",
    "nvidia-single",
    "nvidia-workstation",
    "nvidia-rented",
    "nvidia-multi",
)


def main() -> None:
    issues = collect_config_issues()
    if issues:
        raise SystemExit("\n".join(map(str, issues)))
    profiles = ROOT / "deploy/profiles"
    schema = json.loads((profiles / "schema.json").read_text())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    for name in PROFILES:
        validator.validate(json.loads((profiles / f"{name}.json").read_text()))
    print("config validation OK")


if __name__ == "__main__":
    main()
