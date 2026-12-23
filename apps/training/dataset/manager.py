"""Dataset manager — organize task-based JSONL datasets."""

import hashlib
import os
import re
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[2]
_REPO_ROOT = _SOURCE_ROOT.parent if _SOURCE_ROOT.name == "apps" else _SOURCE_ROOT
DEFAULT_ROOT = Path(os.environ.get("BABILUS_DATA_DIR", _REPO_ROOT / "data")) / "datasets"
ADAPTER_ROOT = Path(os.environ.get("BABILUS_DATA_DIR", _REPO_ROOT / "data")) / "adapters"


def dataset_path(
    task: str, date: str, *, tenant_id: str | None = None, root: Path | None = None
) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", task):
        raise ValueError("Invalid dataset task")
    base = root or DEFAULT_ROOT
    tenant = tenant_id if tenant_id is not None else os.getenv("TRAINING_TENANT_ID")
    if tenant is not None:
        if not tenant.strip():
            raise ValueError("Empty dataset tenant")
        base = base / "tenants" / hashlib.sha256(tenant.encode()).hexdigest()
    return base / task / date


def adapter_path(target: str, date: str) -> Path:
    return ADAPTER_ROOT / target / date
