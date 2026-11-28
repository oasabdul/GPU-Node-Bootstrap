"""Shared test configuration."""

from __future__ import annotations

import pytest

from tests.support import FIXED_NOW, fixture  # noqa: F401


@pytest.fixture
def fixed_now():
    return FIXED_NOW
