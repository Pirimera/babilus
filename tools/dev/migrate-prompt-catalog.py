"""Combine a staged copy of local prompt files into one catalog before upgrading."""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "prompts_dir", type=Path, help="Directory containing default.yaml"
    )
    root = parser.parse_args().prompts_dir
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from babilus_shared.prompt_loader import (
        PROMPT_CATALOG_FILE,
        SUPPORTED_LOCALES,
        validate_prompt_catalog,
    )

    from tools.lib.config_write import (
        ConfigRevisionConflict,
        ConfigWriteUnavailable,
        read_catalog,
        update_catalog,
    )

    target = root / Path(PROMPT_CATALOG_FILE).name
    if target.exists() or target.is_symlink():
        parser.error("catalog.yaml already exists")
    if not (root / "default.yaml").is_file():
        parser.error("default.yaml is required")
    try:
        document = {
            name: read_catalog(root / f"{name}.yaml").document
            for name in ("default", *SUPPORTED_LOCALES)
        }
        if "tasks" not in document["default"]:
            parser.error("default.yaml must contain tasks")
        update_catalog(
            target,
            hashlib.sha256(b"").hexdigest(),
            lambda _: document,
            validate=validate_prompt_catalog,
        )
    except (ConfigRevisionConflict, ConfigWriteUnavailable, ValueError):
        parser.error(
            "Could not migrate prompt files. Check YAML structure and permissions."
        )
    print("Created catalog.yaml. Source files are unchanged.")


if __name__ == "__main__":
    main()
