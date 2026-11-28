"""Stable JSON serialization for machine consumers."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel


def render_json(model: BaseModel) -> str:
    return json.dumps(model.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"


def render_mapping_json(payload: dict[str, Any] | list[Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
