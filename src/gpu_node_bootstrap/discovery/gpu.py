"""NVIDIA GPU and PCI discovery."""

from __future__ import annotations

from dataclasses import dataclass, field

from gpu_node_bootstrap.discovery.parsing import (
    NvidiaSmiHeader,
    NvidiaSmiListing,
    ParseError,
    parse_lspci,
    parse_nvidia_smi_header,
    parse_nvidia_smi_listing,
    parse_nvidia_smi_query_csv,
    parse_proc_driver_version,
    parse_proc_gpu_information,
    parse_topology,
)
from gpu_node_bootstrap.discovery.probes import ProbeLog
from gpu_node_bootstrap.discovery.system import PROBE_ENV
from gpu_node_bootstrap.domain.models import GpuInfo, PciDevice
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.platform.runner import CommandRunner

GPU_QUERY_FIELDS = (
    "name,uuid,pci.bus_id,memory.total,memory.used,utilization.gpu,"
    "temperature.gpu,power.draw,power.limit,power.max_limit,"
    "driver_version,compute_cap"
)


@dataclass
class GpuProbeResult:
    gpus: list[GpuInfo] = field(default_factory=list)
    pci_devices: list[PciDevice] = field(default_factory=list)
    topology_available: bool = False
    header: NvidiaSmiHeader = field(default_factory=NvidiaSmiHeader)
    listing: NvidiaSmiListing = field(default_factory=NvidiaSmiListing)
    driver_version: str | None = None
    proc_information: dict[str, dict[str, str]] = field(default_factory=dict)
    query_ok: bool = False
    query_attempted: bool = False


def probe_gpus(
    runner: CommandRunner,
    fs: FileSystem,
    probes: ProbeLog,
    *,
    timeout: float = 10.0,
) -> GpuProbeResult:
    result = GpuProbeResult()
    query = probes.run(
        runner,
        "nvidia-smi.query",
        [
            "nvidia-smi",
            f"--query-gpu={GPU_QUERY_FIELDS}",
            "--format=csv,noheader,nounits",
        ],
        timeout=timeout,
        env=PROBE_ENV,
    )
    result.query_attempted = True
    parse_failed = False
    if query.ok:
        result.query_ok = True
        try:
            result.gpus = parse_nvidia_smi_query_csv(query.stdout)
        except ParseError as exc:
            parse_failed = True
            probes.parse_failure("nvidia-smi.query", str(exc))

    header_result = probes.run(
        runner,
        "nvidia-smi.header",
        ["nvidia-smi"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if header_result.ok:
        result.header = parse_nvidia_smi_header(header_result.stdout)

    listing_result = probes.run(
        runner,
        "nvidia-smi.list",
        ["nvidia-smi", "-L"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if listing_result.ok:
        try:
            result.listing = parse_nvidia_smi_listing(listing_result.stdout)
        except ParseError as exc:
            probes.parse_failure("nvidia-smi.list", str(exc))

    if not result.gpus and not parse_failed and result.listing.gpus:
        probes.note(
            "nvidia-smi.query.fallback",
            status="warning",
            message="query failed; using nvidia-smi -L for limited GPU identification",
        )
        for index, name, uuid in result.listing.gpus:
            result.gpus.append(
                GpuInfo(
                    index=index,
                    name=name or "Unknown NVIDIA GPU",
                    uuid=uuid,
                    driver_version=result.header.driver_version,
                )
            )

    topology_result = probes.run(
        runner,
        "nvidia-smi.topo",
        ["nvidia-smi", "topo", "-m"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if topology_result.ok:
        matrix = parse_topology(topology_result.stdout)
        if matrix:
            result.topology_available = True
            for gpu in result.gpus:
                gpu.topology = matrix.get(f"GPU{gpu.index}", {})

    lspci_result = probes.run(
        runner,
        "lspci",
        ["lspci", "-D"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if lspci_result.ok:
        try:
            result.pci_devices = parse_lspci(lspci_result.stdout)
        except ParseError as exc:
            probes.parse_failure("lspci", str(exc))

    proc_version = fs.read_text("/proc/driver/nvidia/version")
    if proc_version:
        result.driver_version = parse_proc_driver_version(proc_version)

    info_paths = fs.glob("/proc/driver/nvidia/gpus/*/information")
    for path in info_paths:
        content = fs.read_text(path)
        if content:
            result.proc_information[path] = parse_proc_gpu_information(content)

    if result.driver_version is None:
        result.driver_version = result.header.driver_version
    if result.driver_version is None and result.gpus:
        result.driver_version = result.gpus[0].driver_version
    if result.driver_version:
        for gpu in result.gpus:
            if gpu.driver_version is None:
                gpu.driver_version = result.driver_version
    return result
