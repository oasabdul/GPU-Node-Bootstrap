"""Package version, resolved from installed metadata with a source fallback."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

_PACKAGE_NAME = "gpu-node-bootstrap"
_FALLBACK = "0.1.0"


def _resolve_version() -> str:
    try:
        return version(_PACKAGE_NAME)
    except PackageNotFoundError:  # pragma: no cover - editable installs normally resolve
        return _FALLBACK


__version__ = _resolve_version()
