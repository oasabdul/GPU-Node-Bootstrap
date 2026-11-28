"""Domain models and readiness logic."""

from gpu_node_bootstrap.domain.models import (
    SCHEMA_VERSION,
    CheckResult,
    DiscoveryData,
    DiscoveryResult,
    DoctorReport,
    GpuInfo,
    ReadinessReport,
    ReportSummary,
    SoftwareInfo,
    SystemInfo,
)
from gpu_node_bootstrap.domain.readiness import (
    determine_overall_status,
    exit_code_for_status,
    make_check,
    strict_failure_count,
    summarize,
)

__all__ = [
    "SCHEMA_VERSION",
    "CheckResult",
    "DiscoveryData",
    "DiscoveryResult",
    "DoctorReport",
    "GpuInfo",
    "ReadinessReport",
    "ReportSummary",
    "SoftwareInfo",
    "SystemInfo",
    "determine_overall_status",
    "exit_code_for_status",
    "make_check",
    "strict_failure_count",
    "summarize",
]
