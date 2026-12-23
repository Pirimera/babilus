"""Revisioned YAML updates for platform catalogs on the shared Linux volume."""

from __future__ import annotations

import fcntl
import hashlib
import logging
import os
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, TypeVar

import yaml
from babilus_shared.config_loader import clear_config_yaml_cache
from pydantic import Field

logger = logging.getLogger(__name__)
Revision = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Document = dict[str, Any]
_T = TypeVar("_T")


def require_catalog_field(value: object, expected: type[_T], message: str) -> _T:
    """Treat malformed fields in a catalog or patch as invalid input data."""
    if isinstance(value, expected):
        return value
    raise ValueError(message)


class ConfigRevisionConflict(Exception):
    """The catalog changed since the client loaded it."""


class ConfigWriteUnavailable(Exception):
    """A catalog could not be read or persisted safely."""


@dataclass(frozen=True)
class ConfigSnapshot:
    document: Document
    revision: str


def _snapshot(raw: bytes) -> ConfigSnapshot:
    try:
        document = yaml.safe_load(raw) if raw else {}
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError) as exc:
        raise ConfigWriteUnavailable from exc
    if not isinstance(document, dict):
        raise ConfigWriteUnavailable
    return ConfigSnapshot(document, hashlib.sha256(raw).hexdigest())


def read_catalog(path: Path) -> ConfigSnapshot:
    """Derive content and revision from the same bytes, bypassing runtime caches."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = b""
    except OSError as exc:
        raise ConfigWriteUnavailable from exc
    return _snapshot(raw)


def _publish(
    path: Path,
    directory_fd: int,
    data: bytes,
    recheck: Callable[[], ConfigSnapshot],
) -> None:
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = 0o644

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temp:
            temp_path = Path(temp.name)
            temp.write(data)
            temp.flush()
            os.fchmod(temp.fileno(), mode)
            os.fsync(temp.fileno())
        recheck()
        os.replace(temp_path, path)
    except BaseException:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise

    clear_config_yaml_cache()
    try:
        os.fsync(directory_fd)
    except OSError:
        # The new inode is already visible. Reporting failure would invite a stale retry.
        logger.error("Catalog committed but directory sync failed")


def update_catalog(
    path: Path,
    revision: str,
    transform: Callable[[Document], Document],
    *,
    validate: Callable[[Document], object] | None = None,
) -> ConfigSnapshot:
    """Compare and replace under a directory lock that survives file replacement."""

    def current() -> ConfigSnapshot:
        snapshot = read_catalog(path)
        if snapshot.revision != revision:
            raise ConfigRevisionConflict
        return snapshot

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(directory_fd, fcntl.LOCK_EX)
            document = transform(current().document)
            data = yaml.safe_dump(document, allow_unicode=True, sort_keys=False).encode(
                "utf-8"
            )
            candidate = _snapshot(data)
            if validate is not None:
                validate(candidate.document)
            _publish(path, directory_fd, data, current)
            return candidate
        finally:
            os.close(directory_fd)
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        raise ConfigWriteUnavailable from exc
