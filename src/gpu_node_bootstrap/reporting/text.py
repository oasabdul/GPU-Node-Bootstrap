"""Deterministic human-readable report, validation, and inspection renderers."""

from __future__ import annotations

import textwrap

from gpu_node_bootstrap.domain.models import (
    CheckCatalogueEntry,
    CheckResult,
    DiscoveryResult,
    DoctorReport,
    GpuInfo,
    ReadinessReport,
    SoftwareInfo,
)
from gpu_node_bootstrap.platform.distro import normalize_arch

OVERALL_LABELS = {
    "ready": "READY",
    "degraded": "DEGRADED",
    "not_ready": "NOT READY",
    "unknown": "UNKNOWN",
}
CHECK_LABELS = {
    "ok": "ok",
    "warning": "warn",
    "error": "error",
    "unknown": "unknown",
}
VALIDATION_LABELS = {
    "ok": "PASS",
    "warning": "WARN",
    "error": "FAIL",
    "unknown": "UNVERIFIED",
}


def _gib(value: int | None) -> str:
    return "unknown" if value is None else f"{value / 1024**3:.1f} GiB"


def _distro_label(system: object) -> str:
    version = getattr(system, "version", None)
    distro = getattr(system, "distro", "unknown")
    name = distro.replace("-", " ").title() if distro else "Unknown"
    return f"{name} {version}" if version else name


def _wrap(text: str, width: int, subsequent_indent: str = "") -> list[str]:
    return textwrap.wrap(
        " ".join(text.split()),
        width=width,
        subsequent_indent=subsequent_indent,
        break_long_words=False,
        break_on_hyphens=False,
    ) or [""]


def _check_lines(
    checks: list[CheckResult],
    *,
    width: int,
    labels: dict[str, str],
    include_optional: bool = True,
) -> list[str]:
    lines: list[str] = []
    id_width = max((len(check.id) for check in checks), default=10)
    label_width = max((len(f"[{label}]") for label in labels.values()), default=5)
    prefix_width = 2 + label_width + 1 + id_width + 2
    for check in checks:
        label = labels[check.status]
        optional = "" if check.required else " (optional)"
        status_token = f"[{label}]"
        prefix = f"  {status_token:<{label_width}} {check.id:<{id_width}}  "
        message_lines = _wrap(check.message, max(30, width - prefix_width))
        lines.append(prefix + message_lines[0] + optional)
        for continuation in message_lines[1:]:
            lines.append(" " * prefix_width + continuation)
        if check.remediation and check.status != "ok":
            fix_prefix = " " * prefix_width + "fix: "
            fix_lines = _wrap(
                check.remediation,
                max(30, width - len(fix_prefix)),
            )
            lines.append(fix_prefix + fix_lines[0])
            for continuation in fix_lines[1:]:
                lines.append(" " * len(fix_prefix) + continuation)
        if check.basis != "measured":
            lines.append(" " * prefix_width + f"[{check.basis}]")
    return lines


def _summary_lines(report: ReadinessReport | DoctorReport, *, width: int) -> list[str]:
    summary = report.summary
    return [
        f"  {summary.total} checks: {summary.ok} ok, {summary.warning} warning, "
        f"{summary.error} error, {summary.unknown} unknown",
        f"  Required: {summary.required_failures} failed, "
        f"{summary.required_warnings} warning, {summary.required_unverified} unverified",
        f"  Basis: {summary.basis.get('measured', 0)} measured, "
        f"{summary.basis.get('derived', 0)} derived, "
        f"{summary.basis.get('estimated', 0)} estimated",
    ]


def _system_lines(system: object, width: int) -> list[str]:
    os_label = f"{_distro_label(system)} ({getattr(system, 'kernel', None) or 'kernel unknown'})"
    cpu = getattr(system, "cpu_model", None) or "unknown CPU"
    cpu_count = getattr(system, "cpu_count", None)
    cpu_label = f"{cpu} x{cpu_count}" if cpu_count else cpu
    memory = _gib(getattr(system, "memory_bytes", None))
    available = _gib(getattr(system, "memory_available_bytes", None))
    return [
        f"  OS          : {os_label}",
        f"  Architecture: {normalize_arch(getattr(system, 'architecture', None))}",
        f"  CPU         : {cpu_label}",
        f"  Memory      : {memory} total, {available} available",
    ]


def _gpu_lines(gpus: list[GpuInfo], width: int) -> list[str]:
    if not gpus:
        return ["  No NVIDIA GPUs detected."]
    lines: list[str] = []
    for gpu in gpus:
        lines.append(f"  GPU {gpu.index}: {gpu.name}")
        bits = [
            _gib(gpu.memory_total_bytes),
            f"PCI {gpu.pci_bus_id or 'unknown'}",
            f"UUID {gpu.uuid or 'unknown'}",
            f"{gpu.architecture or 'architecture unknown'} ({gpu.compute_capability or '?'})",
            f"driver {gpu.driver_version or 'unknown'}",
        ]
        lines.append("         " + " | ".join(bits))
        runtime = []
        if gpu.temperature_c is not None:
            runtime.append(f"{gpu.temperature_c:.0f}C")
        if gpu.power_draw_w is not None:
            limit = gpu.power_limit_w or gpu.power_max_w
            runtime.append(f"{gpu.power_draw_w:.0f}W" + (f" / {limit:.0f}W" if limit else ""))
        if gpu.utilization_percent is not None:
            runtime.append(f"util {gpu.utilization_percent:.0f}%")
        if runtime:
            lines.append("         " + " | ".join(runtime))
    return lines


def _software_lines(software: SoftwareInfo) -> list[str]:
    entries = [
        ("Driver", software.driver),
        ("CUDA report", software.cuda),
        ("nvidia-smi", software.nvidia_smi),
        ("Container toolkit", software.container_toolkit),
        ("Docker", software.docker),
        ("NVIDIA Docker runtime", software.docker_gpu_runtime),
        ("DCGM", software.dcgm),
        ("DCGM exporter", software.dcgm_exporter),
        ("Container GPU access", software.container_gpu_access),
    ]
    lines: list[str] = []
    for label, item in entries:
        if item.installed is True:
            value = item.version or "installed"
        elif item.installed is False:
            value = "not installed"
        else:
            value = "unknown"
        lines.append(f"  {label:<23}: {value}")
    return lines


def _disk_lines(system: object) -> list[str]:
    disks = getattr(system, "disks", [])
    if not disks:
        return []
    lines = ["  Filesystems:"]
    for disk in disks[:4]:
        lines.append(f"    {disk.mount:<18} {_gib(disk.available_bytes):>12} free of {_gib(disk.total_bytes)}")
    return lines


def render_report_text(report: ReadinessReport, *, width: int = 100) -> str:
    title = "GPU NODE READINESS REPORT"
    lines = [title, "=" * len(title)]
    lines.extend(
        [
            f"Host        : {report.host}",
            f"Node ID     : {report.node_id} ({report.node_id_source})",
            f"Generated   : {report.generated_at.isoformat(timespec='seconds').replace('+00:00', 'Z')}",
            f"Mode        : {report.mode}",
            f"Overall     : {OVERALL_LABELS[report.overall_status]}",
            "",
            "SYSTEM",
            "------",
        ]
    )
    lines.extend(_system_lines(report.system, width))
    lines.extend(["", "GPU INVENTORY", "-------------"])
    lines.extend(_gpu_lines(report.gpus, width))
    lines.extend(["", "SOFTWARE", "--------"])
    lines.extend(_software_lines(report.software))
    disk_lines = _disk_lines(report.system)
    if disk_lines:
        lines.extend(["", *disk_lines])
    lines.extend(["", "CHECKS", "------"])
    lines.extend(_check_lines(report.checks, width=width, labels=CHECK_LABELS))
    lines.extend(["", "SUMMARY", "-------"])
    lines.extend(_summary_lines(report, width=width))
    return "\n".join(lines) + "\n"


def render_validation_text(
    report: ReadinessReport,
    *,
    width: int = 100,
    strict: bool = False,
) -> str:
    title = "GPU NODE VALIDATION"
    lines = [title, "=" * len(title)]
    lines.extend(
        [
            f"Host        : {report.host}",
            f"Node ID     : {report.node_id}",
            f"Overall     : {OVERALL_LABELS[report.overall_status]}",
            f"Strict mode : {'yes' if strict else 'no'}",
            "",
            "CHECKS",
            "------",
        ]
    )
    lines.extend(_check_lines(report.checks, width=width, labels=VALIDATION_LABELS))
    lines.extend(["", "SUMMARY", "-------"])
    lines.extend(_summary_lines(report, width=width))
    if strict:
        warning_or_unverified = sum(
            1 for check in report.checks if check.status == "warning" or (check.required and check.status == "unknown")
        )
        lines.append(f"  Strict: {warning_or_unverified} warning/unverified check(s) treated as failure")
    return "\n".join(lines) + "\n"


def render_check_catalogue_text(
    specs: list[CheckCatalogueEntry],
    *,
    category: str | None = None,
    width: int = 100,
) -> str:
    title = "GPU BOOTSTRAP CHECK CATALOGUE"
    lines = [title, "=" * len(title), ""]
    scope = f"category {category}" if category else "all categories"
    lines.append(f"{len(specs)} check(s), {scope}. Static registry only; the host was not probed.")
    lines.append("")
    id_width = max((len(spec.id) for spec in specs), default=10)
    severity_width = len("required")
    detail_indent = " " * (id_width + severity_width + 6)
    description_width = max(30, width - len(detail_indent))
    current_category: str | None = None
    for spec in specs:
        if spec.category != current_category:
            if current_category is not None:
                lines.append("")
            current_category = spec.category
            header = spec.category.upper()
            lines.extend([header, "-" * len(header)])
        prefix = f"  {spec.id:<{id_width}}  {spec.severity:<{severity_width}}  "
        description_lines = _wrap(spec.description, description_width)
        lines.append(prefix + description_lines[0])
        lines.extend(detail_indent + line for line in description_lines[1:])
        if spec.condition:
            condition_prefix = "condition: "
            condition_lines = _wrap(
                spec.condition,
                max(30, width - len(detail_indent) - len(condition_prefix)),
            )
            lines.append(detail_indent + condition_prefix + condition_lines[0])
            lines.extend(
                detail_indent + " " * len(condition_prefix) + line for line in condition_lines[1:]
            )
        fix_prefix = "fix: "
        fix_lines = _wrap(
            spec.remediation,
            max(30, width - len(detail_indent) - len(fix_prefix)),
        )
        lines.append(detail_indent + fix_prefix + fix_lines[0])
        lines.extend(detail_indent + " " * len(fix_prefix) + line for line in fix_lines[1:])
    return "\n".join(lines) + "\n"


def render_detection_text(result: DiscoveryResult, *, width: int = 100) -> str:
    title = "NVIDIA GPU NODE DISCOVERY"
    lines = [title, "=" * len(title)]
    lines.extend(
        [
            f"Host        : {result.host}",
            f"Node ID     : {result.node_id} ({result.node_id_source})",
            f"Generated   : {result.generated_at.isoformat(timespec='seconds').replace('+00:00', 'Z')}",
            "",
            "SYSTEM",
            "------",
        ]
    )
    lines.extend(_system_lines(result.system, width))
    lines.extend(["", "GPUS", "----"])
    lines.extend(_gpu_lines(result.gpus, width))
    lines.extend(["", "SOFTWARE", "--------"])
    lines.extend(_software_lines(result.software))
    failed = [probe for probe in result.probes if probe.status == "error"]
    lines.append("")
    lines.append(f"Probes: {len(result.probes)} run, {len(failed)} failed")
    return "\n".join(lines) + "\n"


def render_inspect_text(data: DiscoveryResult, section: str, *, width: int = 100) -> str:
    title = f"NVIDIA GPU NODE INSPECTION: {section.upper()}"
    lines = [title, "=" * len(title)]
    if section in ("os", "all"):
        lines.extend(
            [
                f"Host        : {data.host}",
                f"Node ID     : {data.node_id} ({data.node_id_source})",
                "",
                "SYSTEM",
                "------",
            ]
        )
        lines.extend(_system_lines(data.system, width))
        disk_lines = _disk_lines(data.system)
        if disk_lines:
            lines.extend(["", *disk_lines])
        if data.system.interfaces:
            lines.append("  Interfaces:")
            for interface in data.system.interfaces:
                addresses = ", ".join(interface.addresses) or "no address"
                lines.append(f"    {interface.name:<12} {interface.state:<7} {addresses}")
        if section == "os":
            return "\n".join(lines) + "\n"
        lines.append("")
    if section in ("gpu", "all"):
        lines.extend(["GPUS", "----"])
        lines.extend(_gpu_lines(data.gpus, width))
        if section == "gpu":
            return "\n".join(lines) + "\n"
        lines.append("")
    if section in ("software", "all"):
        lines.extend(["SOFTWARE", "--------"])
        lines.extend(_software_lines(data.software))
    return "\n".join(lines) + "\n"


def render_doctor_text(report: DoctorReport, *, width: int = 100) -> str:
    title = "GPU BOOTSTRAP DOCTOR"
    lines = [title, "=" * len(title)]
    lines.extend(
        [
            f"Host          : {report.host}",
            f"Package       : {report.package_version}",
            f"Python        : {report.python_version}",
            f"Platform      : {report.platform}",
            f"Config        : {report.config_path or '(built-in defaults)'} [{report.config_source}]",
            f"Install ready : {'yes' if report.install_supported else 'no'}",
            f"Overall       : {OVERALL_LABELS[report.overall_status]}",
            "",
            "DIAGNOSTICS",
            "-----------",
        ]
    )
    lines.extend(_check_lines(report.checks, width=width, labels=CHECK_LABELS))
    lines.extend(["", "SUMMARY", "-------"])
    lines.extend(_summary_lines(report, width=width))
    return "\n".join(lines) + "\n"


def render_config_validation(
    *,
    valid: bool,
    path: str | None,
    source: str,
    message: str,
) -> str:
    title = "CONFIGURATION VALIDATION"
    lines = [title, "=" * len(title), f"Path    : {path or '(built-in defaults)'}"]
    lines.append(f"Source  : {source}")
    lines.append(f"Result  : {'valid' if valid else 'invalid'}")
    if message:
        lines.append(f"Detail  : {message}")
    return "\n".join(lines) + "\n"
