"""Discovery orchestration: one read-only pass over the host."""

from __future__ import annotations

import socket
from datetime import UTC, datetime

from gpu_node_bootstrap.config import GpuBootstrapConfig
from gpu_node_bootstrap.discovery.container import probe_container_gpu_access
from gpu_node_bootstrap.discovery.driver_state import DriverState, probe_driver_state
from gpu_node_bootstrap.discovery.gpu import probe_gpus
from gpu_node_bootstrap.discovery.probes import ProbeLog
from gpu_node_bootstrap.discovery.software import probe_software
from gpu_node_bootstrap.discovery.system import probe_system
from gpu_node_bootstrap.domain.models import ContainerObservation, DiscoveryData
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.platform.runner import CommandRunner


def collect_discovery(
    runner: CommandRunner,
    fs: FileSystem,
    config: GpuBootstrapConfig,
    *,
    container_requested: bool = False,
    container_image: str | None = None,
    now: datetime | None = None,
    hostname: str | None = None,
) -> DiscoveryData:
    probes = ProbeLog()
    timeout = config.spec.discovery.command_timeout_seconds
    hostname = hostname or socket.gethostname()

    system = probe_system(runner, fs, probes, timeout=timeout)
    gpu = probe_gpus(runner, fs, probes, timeout=timeout)

    image = container_image or config.spec.discovery.container_image
    if container_requested:
        container = probe_container_gpu_access(
            runner,
            probes,
            image=image,
            timeout=config.spec.discovery.container_timeout_seconds,
        )
    else:
        container = ContainerObservation(
            requested=False,
            detail="not requested; use 'gpu-bootstrap validate --container' to verify",
        )

    software = probe_software(
        runner,
        fs,
        probes,
        gpu,
        container,
        timeout=timeout,
        docker_config_file=config.spec.install.docker_config_file,
    )
    state = probe_driver_state(
        runner,
        fs,
        probes,
        timeout=timeout,
        check_devices=system.os == "linux",
    )

    return DiscoveryData(
        generated_at=now or datetime.now(UTC),
        hostname=hostname,
        system=system,
        gpus=gpu.gpus,
        software=software.software,
        probes=probes.records,
        driver_packages=state.packages,
        driver_packages_known=state.packages_known,
        nouveau_loaded=state.nouveau_loaded,
        dkms_available=state.dkms_available,
        dkms_entries=state.dkms_entries,
        device_nodes=state.device_nodes,
        device_access=state.device_access,
        nvidia_pci_devices=gpu.pci_devices,
        topology_available=gpu.topology_available,
        cuda_version=software.cuda_version,
        dcgm_service_state=software.dcgm_service_state,
        dcgm_exporter_process=software.dcgm_exporter_process,
        dcgm_exporter_port=software.dcgm_exporter_port,
        container=container,
        raw_outputs=probes.raw_outputs,
    )


__all__ = [
    "DriverState",
    "collect_discovery",
    "probe_gpus",
    "probe_software",
    "probe_system",
]
