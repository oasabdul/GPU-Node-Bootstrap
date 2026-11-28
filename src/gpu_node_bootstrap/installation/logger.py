"""Append-only installation log (JSON Lines)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from gpu_node_bootstrap.errors import InstallationError
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.redaction import redact_mapping
from gpu_node_bootstrap.version import __version__


class InstallationLogger:
    """Write one JSON object per line to the configured log.

    Dry runs continue when the default system log is not writable; apply runs
    fail before changing anything if the log cannot be opened.
    """

    def __init__(
        self,
        path: str,
        fs: FileSystem,
        *,
        clock: Callable[[], datetime] | None = None,
        strict: bool = True,
    ) -> None:
        self.path = path
        self._fs = fs
        self._clock = clock or (lambda: datetime.now(UTC))
        self.strict = strict
        self.enabled = True
        self.disabled_reason: str | None = None

    def log(self, event: str, **fields: Any) -> None:
        if not self.enabled:
            return
        payload: dict[str, Any] = {
            "timestamp": self._clock().astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "service": "gpu-bootstrap",
            "version": __version__,
            "event": event,
        }
        redacted = redact_mapping(fields)
        if isinstance(redacted, dict):
            payload.update(redacted)
        line = json.dumps(payload, default=str, ensure_ascii=False) + "\n"
        try:
            self._fs.append_text(self.path, line)
        except OSError as exc:
            self.enabled = False
            self.disabled_reason = str(exc)
            if self.strict:
                raise InstallationError(
                    f"cannot write installation log {self.path}: {exc}. Use --log-file with a writable path."
                ) from exc
