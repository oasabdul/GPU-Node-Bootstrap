"""Hardware tests that require a real NVIDIA GPU and driver.

Run on a GPU node:

    uv run pytest -m gpu -q
"""

from __future__ import annotations

import shutil

import pytest

from gpu_node_bootstrap.discovery import collect_discovery
from gpu_node_bootstrap.platform.filesystem import RealFileSystem
from gpu_node_bootstrap.platform.runner import SubprocessRunner


@pytest.mark.gpu
def test_real_nvidia_smi_and_readiness():
    if shutil.which("nvidia-smi") is None:
        pytest.skip("nvidia-smi is not installed on this host")
    from gpu_node_bootstrap.config import default_config

    runner = SubprocessRunner()
    data = collect_discovery(runner, RealFileSystem(), default_config())
    assert data.gpus, "nvidia-smi did not report any GPUs"
    assert data.software.nvidia_smi.installed is True
    assert data.system.os == "linux"
