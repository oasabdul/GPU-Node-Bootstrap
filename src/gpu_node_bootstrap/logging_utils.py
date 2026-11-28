"""Structured logging to stderr.

CLI stdout is reserved for machine-readable command output. Diagnostics and
logs always go to stderr. ``PAI_LOG_FORMAT=json`` selects JSON Lines; text is
the interactive default.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime
from typing import Any

from gpu_node_bootstrap.redaction import redact
from gpu_node_bootstrap.version import __version__

SERVICE_NAME = "gpu-bootstrap"
_LOGGER_NAME = "gpu_node_bootstrap"
_STANDARD_ATTRS = {
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "module",
    "msecs",
    "message",
    "msg",
    "name",
    "pathname",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "thread",
    "threadName",
    "taskName",
}


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": _timestamp(),
            "level": record.levelname.lower(),
            "service": SERVICE_NAME,
            "version": __version__,
            "message": redact(record.getMessage(), limit=None),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                if isinstance(value, (str, int, float, bool)) or value is None:
                    payload[key] = redact(value, limit=None) if isinstance(value, str) else value
                else:
                    payload[key] = str(value)
        if record.exc_info:
            payload["error_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(payload, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        extras = []
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                extras.append(f"{key}={redact(str(value), limit=None)}")
        suffix = " " + " ".join(extras) if extras else ""
        return (
            f"{_timestamp()} {record.levelname.lower()} "
            f"{SERVICE_NAME}: {redact(record.getMessage(), limit=None)}{suffix}"
        )


def configure_logging(*, debug: bool = False, verbose: bool = False) -> None:
    level_name = os.environ.get("PAI_LOG_LEVEL", "").lower()
    if debug:
        level = logging.DEBUG
    elif verbose:
        level = logging.INFO
    else:
        level = getattr(logging, level_name.upper(), logging.WARNING) if level_name else logging.WARNING
    fmt = os.environ.get("PAI_LOG_FORMAT", "text").lower()
    handler = logging.StreamHandler(stream=sys.stderr)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    root = logging.getLogger(_LOGGER_NAME)
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    root.propagate = False


def get_logger(name: str | None = None) -> logging.Logger:
    return logging.getLogger(f"{_LOGGER_NAME}.{name}" if name else _LOGGER_NAME)
