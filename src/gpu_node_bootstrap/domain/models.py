"""Pydantic models for discovery, checks, and reports.

These models are the public JSON contract. ``SCHEMA_VERSION`` is included in
every machine-readable output so consumers can evolve safely.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

SCHEMA_VERSION = "1.0"

CheckStatus = Literal["ok", "warning", "error", "unknown"]
OverallStatus = Literal["ready", "degraded", "not_ready", "unknown"]
Basis = Literal["measured", "derived", "estimated"]
ReportMode = Literal["live", "demo"]
NodeIdSource = Literal["config", "hostname"]
SectionName = Literal["gpu", "os", "software", "all"]


class DomainModel(BaseModel):
    """Base model with stable JSON serialization of UTC timestamps."""

    model_config = ConfigDict(extra="ignore")

    @field_serializer("generated_at", check_fields=False)
    def _serialize_generated_at(self, value: datetime) -> str:
        return format_utc(value)


def format_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class DiskInfo(BaseModel):
    filesystem: str
    mount: str
    total_bytes: int | None = None
    used_bytes: int | None = None
    available_bytes: int | None = None
    percent_used: float | None = None


class InterfaceInfo(BaseModel):
    name: str
    state: Literal["up", "down", "unknown"] = "unknown"
    addresses: list[str] = Field(default_factory=list)
    mac: str | None = None
    mtu: int | None = None


class SystemInfo(BaseModel):
    os: str = "unknown"
    distro: str = "unknown"
    version: str | None = None
    codename: str | None = None
    kernel: str | None = None
    architecture: str | None = None
    cpu_model: str | None = None
    cpu_count: int | None = None
    memory_bytes: int | None = None
    memory_available_bytes: int | None = None
    disks: list[DiskInfo] = Field(default_factory=list)
    interfaces: list[InterfaceInfo] = Field(default_factory=list)
    supported_os: bool = False


class GpuInfo(BaseModel):
    index: int
    name: str
    uuid: str | None = None
    pci_bus_id: str | None = None
    memory_total_bytes: int | None = None
    memory_used_bytes: int | None = None
    utilization_percent: float | None = None
    temperature_c: float | None = None
    power_draw_w: float | None = None
    power_limit_w: float | None = None
    power_max_w: float | None = None
    driver_version: str | None = None
    compute_capability: str | None = None
    architecture: str | None = None
    topology: dict[str, str] = Field(default_factory=dict)
    mig_devices: list[str] = Field(default_factory=list)


class SoftwareItem(BaseModel):
    name: str
    installed: bool | None = None
    version: str | None = None
    path: str | None = None
    detail: str | None = None
    measured: bool = True


class SoftwareInfo(BaseModel):
    driver: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="driver"))
    cuda: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="cuda"))
    container_toolkit: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="container_toolkit"))
    docker: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="docker"))
    docker_gpu_runtime: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="docker_gpu_runtime"))
    nvidia_smi: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="nvidia_smi"))
    dcgm: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="dcgm"))
    dcgm_exporter: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="dcgm_exporter"))
    container_gpu_access: SoftwareItem = Field(default_factory=lambda: SoftwareItem(name="container_gpu_access"))


class CheckResult(BaseModel):
    id: str
    category: str
    status: CheckStatus
    message: str
    remediation: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    measured: bool = True
    basis: Basis = "measured"
    required: bool = True


class CheckCatalogueEntry(BaseModel):
    """Static metadata for one validation check, without host evidence."""

    id: str
    category: str
    required: bool
    severity: Literal["required", "optional"]
    condition: str | None = None
    description: str
    remediation: str


class ReportSummary(BaseModel):
    total: int
    ok: int
    warning: int
    error: int
    unknown: int
    required_failures: int
    required_warnings: int
    required_unverified: int
    basis: dict[str, int] = Field(default_factory=dict)


class DiscoveryResult(DomainModel):
    schema_version: str = SCHEMA_VERSION
    generated_at: datetime
    host: str
    node_id: str
    node_id_source: NodeIdSource
    system: SystemInfo
    gpus: list[GpuInfo]
    software: SoftwareInfo
    probes: list[ProbeInfo] = Field(default_factory=list)


class ProbeInfo(BaseModel):
    id: str
    command: str
    status: Literal["ok", "warning", "error", "unknown"]
    message: str
    exit_code: int | None = None


class ReadinessReport(DomainModel):
    schema_version: str = SCHEMA_VERSION
    generated_at: datetime
    host: str
    node_id: str
    node_id_source: NodeIdSource
    mode: ReportMode = "live"
    system: SystemInfo
    gpus: list[GpuInfo]
    software: SoftwareInfo
    overall_status: OverallStatus
    checks: list[CheckResult]
    summary: ReportSummary


class DoctorReport(DomainModel):
    schema_version: str = SCHEMA_VERSION
    generated_at: datetime
    host: str
    package_version: str
    python_version: str
    platform: str
    config_path: str | None = None
    config_source: str
    install_supported: bool | None = None
    overall_status: OverallStatus
    checks: list[CheckResult]
    summary: ReportSummary


# ---------------------------------------------------------------------------
# Internal discovery inventory (not part of the public detect/report contract)


class DriverPackageInfo(BaseModel):
    name: str
    version: str | None = None
    status: str | None = None


class DkmsEntry(BaseModel):
    module: str
    version: str | None = None
    kernel: str | None = None
    state: str


class PciDevice(BaseModel):
    address: str
    device_class: str
    description: str
    vendor_id: str | None = None
    device_id: str | None = None


class ContainerObservation(BaseModel):
    requested: bool = False
    image: str | None = None
    attempted: bool = False
    visible: bool | None = None
    gpu_count: int | None = None
    detail: str | None = None


class DiscoveryData(DomainModel):
    generated_at: datetime
    hostname: str
    system: SystemInfo
    gpus: list[GpuInfo] = Field(default_factory=list)
    software: SoftwareInfo = Field(default_factory=SoftwareInfo)
    probes: list[ProbeInfo] = Field(default_factory=list)
    driver_packages: list[DriverPackageInfo] = Field(default_factory=list)
    driver_packages_known: bool = False
    nouveau_loaded: bool | None = None
    dkms_available: bool = False
    dkms_entries: list[DkmsEntry] = Field(default_factory=list)
    device_nodes: list[str] = Field(default_factory=list)
    device_access: bool | None = None
    nvidia_pci_devices: list[PciDevice] = Field(default_factory=list)
    topology_available: bool = False
    cuda_version: str | None = None
    dcgm_service_state: str = "unknown"
    dcgm_exporter_process: bool | None = None
    dcgm_exporter_port: bool | None = None
    container: ContainerObservation = Field(default_factory=ContainerObservation)
    raw_outputs: dict[str, str] = Field(default_factory=dict, exclude=True)

    def probe(self, probe_id: str) -> ProbeInfo | None:
        for item in self.probes:
            if item.id == probe_id:
                return item
        return None

    def discover_result(self, node_id: str, node_id_source: NodeIdSource) -> DiscoveryResult:
        return DiscoveryResult(
            generated_at=self.generated_at,
            host=self.hostname,
            node_id=node_id,
            node_id_source=node_id_source,
            system=self.system,
            gpus=self.gpus,
            software=self.software,
            probes=self.probes,
        )
