"""Secret redaction for verbose evidence and logs."""

from __future__ import annotations

import re

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?i)(authorization\s*:\s*(?:bearer|basic)\s+)\S+"),
        r"\1<redacted>",
    ),
    (
        re.compile(
            r"(?i)((?:api[_-]?key|access[_-]?key|secret[_-]?key|token|secret|password|passwd)"
            r"\s*[:=]\s*)\S+"
        ),
        r"\1<redacted>",
    ),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{12,})\b"), "<redacted>"),
    (re.compile(r"\b(hf_[A-Za-z0-9]{20,})\b"), "<redacted>"),
    (re.compile(r"\b(ghp_[A-Za-z0-9]{20,})\b"), "<redacted>"),
    (
        re.compile(r"(?<![\w/])(?:/[\w.-]+)*/(?:\.ssh|\.aws|\.gnupg|secrets?|credentials?)/[\w./-]+"),
        "<redacted-path>",
    ),
)


def redact(text: str, limit: int | None = 4000) -> str:
    """Remove common credential shapes and sensitive directory paths."""

    result = text
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    if limit is not None and len(result) > limit:
        result = result[: limit - 3] + "..."
    return result


def redact_mapping(value: object) -> object:
    if isinstance(value, str):
        return redact(value, limit=None)
    if isinstance(value, dict):
        return {key: redact_mapping(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_mapping(item) for item in value]
    return value
