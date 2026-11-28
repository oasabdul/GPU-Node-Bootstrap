"""Environment diagnostics for the ``doctor`` command."""

from __future__ import annotations

import os
import platform
import sys
from datetime import datetime

from gpu_node_bootstrap.config import GpuBootstrapConfig
from gpu_node_bootstrap.domain.models import (
    DiscoveryData,
    DoctorReport,
)
from gpu_node_bootstrap.domain.readiness import (
    determine_overall_status,
    make_check,
    summarize,
)
from gpu_node_bootstrap.platform.distro import DistroInfo, adapter_for
from gpu_node_bootstrap.platform.filesystem import FileSystem, first_existing_parent
from gpu_node_bootstrap.version import __version__


def build_doctor_report(
    *,
    data: DiscoveryData,
    config: GpuBootstrapConfig,
    fs: FileSystem,
    config_path: str | None,
    config_source: str,
    config_error: str | None,
    is_root: bool,
    now: datetime | None = None,
) -> DoctorReport:
    checks = []
    python_version = platform.python_version()
    python_ok = sys.version_info >= (3, 11)
    checks.append(
        make_check(
            check_id="doctor.python",
            category="environment",
            status="ok" if python_ok else "error",
            message=f"Python {python_version} {'meets' if python_ok else 'does not meet'} the >=3.11 requirement",
            remediation=None if python_ok else "Use Python 3.11 or newer.",
            evidence={"python_version": python_version, "required": ">=3.11"},
            required=True,
        )
    )
    checks.append(
        make_check(
            check_id="doctor.package",
            category="environment",
            status="ok",
            message=f"gpu-bootstrap {__version__} is importable and running",
            evidence={"version": __version__},
            required=False,
        )
    )

    if config_error:
        checks.append(
            make_check(
                check_id="doctor.config",
                category="config",
                status="error",
                message=f"configuration is invalid: {config_error}",
                remediation="Run 'gpu-bootstrap config validate' and fix the reported field.",
                required=True,
            )
        )
    else:
        checks.append(
            make_check(
                check_id="doctor.config",
                category="config",
                status="ok",
                message=f"configuration is valid ({config_source})",
                evidence={
                    "path": config_path,
                    "source": config_source,
                    "node_id": config.spec.node_id,
                },
                required=True,
            )
        )

    distro = DistroInfo(
        id=data.system.distro,
        name=(
            data.system.distro.title()
            if data.system.distro and data.system.distro != "unknown"
            else (data.system.os.title() or "Unknown")
        ),
        version_id=data.system.version,
        codename=data.system.codename,
        arch=data.system.architecture or "unknown",
    )
    adapter = adapter_for(distro)
    decision = adapter.support()
    checks.append(
        make_check(
            check_id="doctor.platform",
            category="platform",
            status="warning" if decision.status != "ok" else "ok",
            message=decision.message,
            remediation=decision.remediation,
            evidence={
                "os": data.system.os,
                "distro": data.system.distro,
                "version": data.system.version,
                "architecture": data.system.architecture,
            },
            required=False,
        )
    )
    checks.append(
        make_check(
            check_id="doctor.privileges",
            category="permissions",
            status="ok" if is_root else "warning",
            message=(
                "running as root; install/configure can apply changes"
                if is_root
                else "not running as root; read-only commands work, apply requires sudo"
            ),
            remediation=None if is_root else "Use sudo for install/configure with --yes.",
            evidence={"is_root": is_root},
            required=False,
        )
    )

    log_path = config.spec.install.log_file
    parent = first_existing_parent(fs, log_path)
    writable = parent is not None and fs.access(parent, os.W_OK)
    checks.append(
        make_check(
            check_id="doctor.log",
            category="storage",
            status="ok" if writable else "warning",
            message=(
                f"installation log directory is writable: {parent}"
                if writable
                else f"installation log path is not writable without elevation: {log_path}"
            ),
            remediation=None if writable else "Apply with sudo or pass --log-file.",
            evidence={"path": log_path, "nearest_writable_parent": parent},
            required=False,
        )
    )

    nvidia_smi = data.software.nvidia_smi
    checks.append(
        make_check(
            check_id="doctor.nvidia_smi",
            category="gpu",
            status="ok" if nvidia_smi.installed else "warning",
            message=(
                f"nvidia-smi {nvidia_smi.version or ''} found".strip()
                if nvidia_smi.installed
                else "nvidia-smi not found; GPU readiness cannot be evaluated"
            ),
            remediation=None if nvidia_smi.installed else "Install a supported NVIDIA driver.",
            evidence={"path": nvidia_smi.path, "version": nvidia_smi.version},
            required=False,
        )
    )
    checks.append(
        make_check(
            check_id="doctor.gpus",
            category="gpu",
            status="ok" if data.gpus else "warning",
            message=(f"{len(data.gpus)} NVIDIA GPU(s) visible" if data.gpus else "no NVIDIA GPUs visible on this host"),
            remediation=(None if data.gpus else "Run on a GPU host or verify PCI/driver visibility."),
            evidence={"count": len(data.gpus)},
            required=False,
        )
    )

    docker = data.software.docker
    docker_daemon = any(
        data.probe(probe_id) and data.probe(probe_id).status == "ok"  # type: ignore[union-attr]
        for probe_id in ("docker.info.json", "docker.info")
    )
    checks.append(
        make_check(
            check_id="doctor.docker",
            category="docker",
            status="ok" if (docker.installed and docker_daemon) else "warning",
            message=(
                f"Docker {docker.version or ''} daemon reachable".strip()
                if docker.installed and docker_daemon
                else "Docker or its daemon is unavailable"
            ),
            remediation=None if docker.installed and docker_daemon else "Install/start Docker Engine.",
            evidence={"installed": docker.installed, "daemon_reachable": docker_daemon},
            required=False,
        )
    )
    toolkit = data.software.container_toolkit
    checks.append(
        make_check(
            check_id="doctor.toolkit",
            category="toolkit",
            status="ok" if toolkit.installed else "warning",
            message=(
                f"NVIDIA Container Toolkit {toolkit.version or ''} installed".strip()
                if toolkit.installed
                else "NVIDIA Container Toolkit not detected"
            ),
            remediation=None if toolkit.installed else "Install the official NVIDIA Container Toolkit.",
            required=False,
        )
    )
    dcgm = data.software.dcgm
    checks.append(
        make_check(
            check_id="doctor.dcgm",
            category="dcgm",
            status="ok" if dcgm.installed else "warning",
            message=(
                f"DCGM {dcgm.version or ''} installed".strip()
                if dcgm.installed
                else "DCGM is not installed (monitoring optional)"
            ),
            remediation=None if dcgm.installed else "Install DCGM if Prometheus telemetry is required.",
            required=False,
        )
    )

    overall = determine_overall_status(checks)
    return DoctorReport(
        generated_at=now or data.generated_at,
        host=data.hostname,
        package_version=__version__,
        python_version=python_version,
        platform=f"{data.system.os}/{data.system.architecture or 'unknown'}",
        config_path=config_path,
        config_source=config_source,
        install_supported=decision.status == "ok",
        overall_status=overall,
        checks=checks,
        summary=summarize(checks),
    )
