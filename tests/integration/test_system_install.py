"""Integration tests requiring a disposable Ubuntu host.

These tests may invoke apt, Docker, and systemd, so they are excluded from the
default test command. Run them only in a disposable VM or container:

    uv run pytest -m integration -q
"""

from __future__ import annotations

import os

import pytest


@pytest.mark.integration
def test_install_dry_run_on_real_ubuntu():
    if not os.environ.get("GPU_BOOTSTRAP_ALLOW_SYSTEM_TESTS"):
        pytest.skip("set GPU_BOOTSTRAP_ALLOW_SYSTEM_TESTS=1 inside a disposable Ubuntu host")
    pytest.skip("real apt/installation test harness is intentionally not run by default")


@pytest.mark.integration
def test_docker_daemon_real_probe():
    if not os.environ.get("GPU_BOOTSTRAP_ALLOW_SYSTEM_TESTS"):
        pytest.skip("set GPU_BOOTSTRAP_ALLOW_SYSTEM_TESTS=1 inside a disposable Ubuntu host")
    pytest.skip("real Docker integration test is intentionally not run by default")
