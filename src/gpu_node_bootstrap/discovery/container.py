"""Optional, explicitly requested container GPU visibility probe.

The probe never pulls an image. It either uses a caller-supplied local image
or selects an NVIDIA CUDA image already present on the host, then runs
``nvidia-smi -L`` with ``--pull=never`` and ``--gpus all``.
"""

from __future__ import annotations

from gpu_node_bootstrap.discovery.parsing import (
    parse_gpu_count_from_container_output,
    select_local_nvidia_image,
)
from gpu_node_bootstrap.discovery.probes import ProbeLog
from gpu_node_bootstrap.discovery.system import PROBE_ENV
from gpu_node_bootstrap.domain.models import ContainerObservation
from gpu_node_bootstrap.platform.runner import CommandRunner

_GPU_FAILURE_MARKERS = (
    "could not select device driver",
    "no nvidia gpu",
    "no devices found",
    "unable to find the nvidia runtime",
    "unknown runtime",
    "nvidia-container-cli",
    "failed to initialize nvml",
)
_DAEMON_MARKERS = (
    "cannot connect to the docker daemon",
    "permission denied while trying to connect",
    "docker daemon is not running",
)


def probe_container_gpu_access(
    runner: CommandRunner,
    probes: ProbeLog,
    *,
    image: str | None = None,
    timeout: float = 90.0,
) -> ContainerObservation:
    observation = ContainerObservation(requested=True, image=image)
    if runner.which("docker") is None:
        observation.detail = "docker was not found on PATH; container GPU access not verified"
        return observation

    local_image = image
    if local_image:
        inspect = probes.run(
            runner,
            "docker.image.inspect",
            ["docker", "image", "inspect", "--format", "{{.Id}}", local_image],
            timeout=10.0,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if not inspect.ok:
            observation.detail = f"image {local_image!r} is not present locally; refusing to pull it silently"
            return observation
    else:
        listing = probes.run(
            runner,
            "docker.image.list",
            ["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"],
            timeout=10.0,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if not listing.ok:
            observation.detail = f"could not list local images: {listing.failure_summary(160)}"
            return observation
        local_image = select_local_nvidia_image(listing.stdout.splitlines())
        if local_image is None:
            observation.detail = (
                "no local NVIDIA CUDA image found; pass --container-image with an image "
                "already present (the probe never pulls images)"
            )
            return observation

    observation.image = local_image
    observation.attempted = True
    result = probes.run(
        runner,
        "docker.run.gpu",
        [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--gpus",
            "all",
            local_image,
            "nvidia-smi",
            "-L",
        ],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    output = result.combined_output()
    lowered = output.lower()
    if result.ok:
        count = parse_gpu_count_from_container_output(output)
        observation.gpu_count = count
        observation.visible = bool(count)
        observation.detail = (
            f"{count} GPU(s) visible inside {local_image}"
            if count
            else f"container ran but nvidia-smi reported no GPUs ({local_image})"
        )
    elif any(marker in lowered for marker in _DAEMON_MARKERS):
        observation.visible = None
        observation.detail = f"docker could not run the container: {result.failure_summary(180)}"
    elif any(marker in lowered for marker in _GPU_FAILURE_MARKERS):
        observation.visible = False
        observation.detail = f"container started but NVIDIA GPU access failed: {result.failure_summary(180)}"
    elif "nvidia-smi" in lowered and ("not found" in lowered or "no such file" in lowered):
        observation.visible = None
        observation.detail = f"image {local_image!r} does not contain nvidia-smi; GPU access unverified"
    else:
        observation.visible = None
        observation.detail = f"container probe failed without a clear GPU verdict: {result.failure_summary(180)}"
    return observation
