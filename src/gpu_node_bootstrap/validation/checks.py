"""Readiness checks with explicit evidence, severity, and remediation."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from gpu_node_bootstrap.config import GpuBootstrapConfig
from gpu_node_bootstrap.discovery.parsing import driver_branches
from gpu_node_bootstrap.domain.models import (
    CheckCatalogueEntry,
    CheckResult,
    CheckStatus,
    DiscoveryData,
    SoftwareItem,
)
from gpu_node_bootstrap.domain.readiness import make_check
from gpu_node_bootstrap.platform.distro import (
    SUPPORTED_ARCHITECTURES,
    DistroAdapter,
    DistroInfo,
    adapter_for,
    normalize_arch,
    parse_kernel_version,
)
from gpu_node_bootstrap.redaction import redact


@dataclass(frozen=True)
class CheckContext:
    data: DiscoveryData
    config: GpuBootstrapConfig
    adapter: DistroAdapter
    verbose: bool = False


@dataclass(frozen=True)
class CheckSpec:
    """Static check metadata plus the callable that evaluates it.

    The metadata lives here so ``gpu-bootstrap checks`` can describe the
    catalogue without constructing a discovery context or probing the host.
    Runtime results keep their situation-specific remediation.
    """

    id: str
    category: str
    function: Callable[[CheckContext], CheckResult]
    description: str
    remediation: str
    required: bool = True
    condition: str | None = None

    def catalogue_entry(self) -> CheckCatalogueEntry:
        return CheckCatalogueEntry(
            id=self.id,
            category=self.category,
            required=self.required,
            severity="required" if self.required else "optional",
            condition=self.condition,
            description=self.description,
            remediation=self.remediation,
        )


def build_context(
    data: DiscoveryData,
    config: GpuBootstrapConfig,
    *,
    verbose: bool = False,
) -> CheckContext:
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
    return CheckContext(
        data=data,
        config=config,
        adapter=adapter_for(distro),
        verbose=verbose,
    )


def _raw(ctx: CheckContext, *probe_ids: str) -> dict[str, object]:
    if not ctx.verbose:
        return {}
    outputs = {
        probe_id: redact(ctx.data.raw_outputs[probe_id], limit=1500)
        for probe_id in probe_ids
        if probe_id in ctx.data.raw_outputs
    }
    return {"raw_output": outputs} if outputs else {}


def _probe_status(ctx: CheckContext, probe_id: str) -> str | None:
    probe = ctx.data.probe(probe_id)
    return probe.status if probe else None


def _probe_message(ctx: CheckContext, probe_id: str) -> str | None:
    probe = ctx.data.probe(probe_id)
    return f"{probe.command}: {probe.message}" if probe else None


def _gib(value: int | None) -> str:
    if value is None:
        return "unknown"
    return f"{value / 1024**3:.1f} GiB"


def _fmt_bool(value: bool | None) -> str:
    return {True: "yes", False: "no", None: "unknown"}[value]


# ---------------------------------------------------------------------------
# Operating system


def check_os_supported(ctx: CheckContext) -> CheckResult:
    decision = ctx.adapter.support()
    status: CheckStatus = decision.status
    return make_check(
        check_id="os.supported",
        category="os",
        status=status,
        message=decision.message,
        remediation=decision.remediation,
        evidence={
            "os": ctx.data.system.os,
            "distro": ctx.data.system.distro,
            "version": ctx.data.system.version,
            "supported": decision.status == "ok",
        },
        required=True,
        basis="derived",
    )


def check_architecture(ctx: CheckContext) -> CheckResult:
    arch = normalize_arch(ctx.data.system.architecture)
    supported = arch in SUPPORTED_ARCHITECTURES
    return make_check(
        check_id="os.architecture",
        category="os",
        status="ok" if supported else "error",
        message=(
            f"architecture {arch} is supported" if supported else f"architecture {arch or 'unknown'} is not supported"
        ),
        remediation=None if supported else "Use x86_64 or aarch64 hardware.",
        evidence={"architecture": arch, "supported": list(SUPPORTED_ARCHITECTURES)},
        required=True,
        basis="derived",
    )


def check_kernel(ctx: CheckContext) -> CheckResult:
    kernel = ctx.data.system.kernel
    version = parse_kernel_version(kernel)
    if version is None:
        return make_check(
            check_id="os.kernel",
            category="os",
            status="unknown",
            message="kernel version could not be determined",
            evidence={"kernel": kernel},
            required=False,
        )
    if version < (5, 15):
        return make_check(
            check_id="os.kernel",
            category="os",
            status="warning",
            message=f"kernel {kernel} is older than the Ubuntu LTS baseline (5.15)",
            remediation="Use the distribution kernel or a supported NVIDIA DKMS build.",
            evidence={"kernel": kernel},
            required=False,
        )
    return make_check(
        check_id="os.kernel",
        category="os",
        status="ok",
        message=f"kernel {kernel} meets the 5.15 baseline",
        evidence={"kernel": kernel, "minimum": "5.15"},
        required=False,
    )


# ---------------------------------------------------------------------------
# GPU and driver


def check_nvidia_smi(ctx: CheckContext) -> CheckResult:
    item = ctx.data.software.nvidia_smi
    probe = ctx.data.probe("nvidia-smi.query")
    if item.installed is False:
        return make_check(
            check_id="gpu.nvidia_smi",
            category="gpu",
            status="error",
            message="nvidia-smi was not found; NVIDIA driver tooling is unavailable",
            remediation=(
                "Install a supported NVIDIA data-center driver from the distribution or NVIDIA, then re-run detect."
            ),
            evidence={"path": item.path, "probe": probe.status if probe else None},
            required=True,
        )
    if item.installed is None:
        return make_check(
            check_id="gpu.nvidia_smi",
            category="gpu",
            status="unknown",
            message="nvidia-smi presence could not be determined",
            required=True,
        )
    if probe is not None and probe.status == "error":
        return make_check(
            check_id="gpu.nvidia_smi",
            category="gpu",
            status="error",
            message=f"nvidia-smi exists but is not functional: {probe.message}",
            remediation="Check the driver installation and kernel module status.",
            evidence={"path": item.path, "probe": probe.message, **_raw(ctx, "nvidia-smi.query")},
            required=True,
        )
    return make_check(
        check_id="gpu.nvidia_smi",
        category="gpu",
        status="ok",
        message=f"nvidia-smi {item.version or ''} is functional".strip(),
        evidence={
            "path": item.path,
            "version": item.version,
            "probe": probe.status if probe else None,
            **_raw(ctx, "nvidia-smi.query"),
        },
        required=True,
    )


def check_gpus_present(ctx: CheckContext) -> CheckResult:
    count = len(ctx.data.gpus)
    if count:
        names = sorted({gpu.name for gpu in ctx.data.gpus})
        return make_check(
            check_id="gpu.devices_present",
            category="gpu",
            status="ok",
            message=f"{count} NVIDIA GPU(s) detected: {', '.join(names)}",
            evidence={
                "count": count,
                "names": names,
                **_raw(ctx, "nvidia-smi.query"),
            },
            required=True,
        )
    probe = ctx.data.probe("nvidia-smi.query")
    detail = f" ({probe.message})" if probe and probe.status != "ok" else ""
    return make_check(
        check_id="gpu.devices_present",
        category="gpu",
        status="error",
        message=f"No NVIDIA GPUs were discovered{detail}",
        remediation=(
            "Confirm physical GPUs, power, PCI enumeration, and driver binding. "
            "Run 'lspci -D | grep -i nvidia' and 'nvidia-smi -L'."
        ),
        evidence={
            "count": 0,
            "nvidia_smi_query": probe.status if probe else None,
            "pci_devices": len(ctx.data.nvidia_pci_devices),
            **_raw(ctx, "nvidia-smi.query", "lspci"),
        },
        required=True,
    )


def check_driver_loaded(ctx: CheckContext) -> CheckResult:
    item = ctx.data.software.driver
    if item.version:
        return make_check(
            check_id="gpu.driver_loaded",
            category="driver",
            status="ok",
            message=f"NVIDIA driver {item.version} is loaded",
            evidence={
                "version": item.version,
                "source": item.path or "nvidia-smi",
                "nvidia_smi_functional": ctx.data.software.nvidia_smi.installed,
            },
            required=True,
        )
    return make_check(
        check_id="gpu.driver_loaded",
        category="driver",
        status="error",
        message="no loaded NVIDIA driver version was detected",
        remediation=(
            "Install the NVIDIA driver for this kernel, verify the nvidia kernel module "
            "is loaded, then reboot if required."
        ),
        evidence={"nvidia_smi_installed": ctx.data.software.nvidia_smi.installed},
        required=True,
    )


def check_cuda_reported(ctx: CheckContext) -> CheckResult:
    version = ctx.data.cuda_version
    if version:
        return make_check(
            check_id="gpu.cuda_reported",
            category="cuda",
            status="ok",
            message=f"nvidia-smi reports CUDA compatibility with CUDA {version}",
            evidence={
                "cuda_version": version,
                "source": "nvidia-smi header",
                "inferred_from_driver_version": False,
            },
            required=True,
        )
    if ctx.data.software.nvidia_smi.installed:
        return make_check(
            check_id="gpu.cuda_reported",
            category="cuda",
            status="warning",
            message="nvidia-smi did not report a CUDA version; compatibility is unverified",
            remediation="Inspect the nvidia-smi header and driver installation.",
            evidence={"source": "nvidia-smi header", "inferred": False},
            required=True,
        )
    return make_check(
        check_id="gpu.cuda_reported",
        category="cuda",
        status="unknown",
        message="CUDA compatibility cannot be verified without a functional nvidia-smi",
        required=True,
    )


def check_gpu_memory(ctx: CheckContext) -> CheckResult:
    if not ctx.data.gpus:
        return make_check(
            check_id="gpu.memory",
            category="gpu",
            status="unknown",
            message="GPU memory cannot be checked without a detected GPU",
            required=False,
        )
    totals = [gpu.memory_total_bytes for gpu in ctx.data.gpus]
    if all(total is None for total in totals):
        return make_check(
            check_id="gpu.memory",
            category="gpu",
            status="unknown",
            message="GPU memory totals were not reported by nvidia-smi",
            evidence={"gpus": len(ctx.data.gpus)},
            required=False,
        )
    threshold = ctx.config.spec.thresholds.max_gpu_memory_used_percent
    used_percents: list[float] = []
    for gpu in ctx.data.gpus:
        if gpu.memory_total_bytes and gpu.memory_used_bytes is not None:
            used_percents.append(gpu.memory_used_bytes / gpu.memory_total_bytes * 100)
    if any(percent >= threshold for percent in used_percents):
        worst = max(used_percents)
        return make_check(
            check_id="gpu.memory",
            category="gpu",
            status="warning",
            message=f"GPU memory is already {worst:.1f}% used (threshold {threshold:g}%)",
            remediation="Stop idle workloads or choose another node before deploying inference.",
            evidence={
                "total_gib": [_gib(total) for total in totals],
                "used_percent": [round(value, 1) for value in used_percents],
            },
            required=False,
        )
    return make_check(
        check_id="gpu.memory",
        category="gpu",
        status="ok",
        message=f"GPU memory reported: {', '.join(_gib(total) for total in totals)}",
        evidence={"total_gib": [_gib(total) for total in totals]},
        required=False,
        basis="derived",
    )


def check_gpu_thermal(ctx: CheckContext) -> CheckResult:
    if not ctx.data.gpus:
        return make_check(
            check_id="gpu.thermal",
            category="gpu",
            status="unknown",
            message="GPU thermal state cannot be checked without a detected GPU",
            required=False,
        )
    temperatures = [gpu.temperature_c for gpu in ctx.data.gpus if gpu.temperature_c is not None]
    if not temperatures:
        return make_check(
            check_id="gpu.thermal",
            category="gpu",
            status="unknown",
            message="GPU temperatures were not reported by nvidia-smi",
            required=False,
        )
    limit = ctx.config.spec.thresholds.max_gpu_temperature_c
    hot = [value for value in temperatures if value >= limit]
    over_power = [
        gpu
        for gpu in ctx.data.gpus
        if gpu.power_draw_w is not None and gpu.power_max_w is not None and gpu.power_draw_w > gpu.power_max_w * 1.05
    ]
    if hot or over_power:
        parts = []
        if hot:
            parts.append(f"temperature {max(hot):.0f}C at/above limit {limit:.0f}C")
        if over_power:
            parts.append(f"{len(over_power)} GPU(s) drawing above maximum power")
        return make_check(
            check_id="gpu.thermal",
            category="gpu",
            status="warning",
            message="; ".join(parts),
            remediation="Check cooling, airflow, and GPU power configuration.",
            evidence={
                "temperatures_c": temperatures,
                "limit_c": limit,
                "over_power_gpus": [gpu.index for gpu in over_power],
            },
            required=False,
        )
    return make_check(
        check_id="gpu.thermal",
        category="gpu",
        status="ok",
        message=f"GPU thermals normal (max {max(temperatures):.0f}C, limit {limit:.0f}C)",
        evidence={"temperatures_c": temperatures, "limit_c": limit},
        required=False,
    )


def check_gpu_architecture(ctx: CheckContext) -> CheckResult:
    if not ctx.data.gpus:
        return make_check(
            check_id="gpu.architecture",
            category="gpu",
            status="unknown",
            message="GPU architecture cannot be checked without a detected GPU",
            required=False,
        )
    caps = [gpu.compute_capability for gpu in ctx.data.gpus]
    if all(cap is None for cap in caps):
        return make_check(
            check_id="gpu.architecture",
            category="gpu",
            status="unknown",
            message="compute capability was not reported by nvidia-smi",
            required=False,
        )
    if any(cap is None for cap in caps):
        return make_check(
            check_id="gpu.architecture",
            category="gpu",
            status="warning",
            message=(f"compute capability is missing for {sum(cap is None for cap in caps)} GPU(s)"),
            remediation="Confirm that nvidia-smi reports complete GPU attributes.",
            evidence={"compute_capabilities": caps},
            required=False,
            basis="derived",
        )
    old = []
    for cap in caps:
        if not cap:
            continue
        try:
            major = int(cap.split(".", 1)[0])
        except ValueError:
            continue
        if major < 7:
            old.append(cap)
    architectures = sorted({gpu.architecture or "Unknown" for gpu in ctx.data.gpus})
    if old:
        return make_check(
            check_id="gpu.architecture",
            category="gpu",
            status="warning",
            message=f"older compute capability detected: {', '.join(old)}",
            remediation="Prefer Volta (7.0) or newer GPUs for modern inference runtimes.",
            evidence={"compute_capabilities": caps, "architectures": architectures},
            required=False,
            basis="derived",
        )
    return make_check(
        check_id="gpu.architecture",
        category="gpu",
        status="ok",
        message=f"GPU architecture {', '.join(architectures)} (compute {', '.join(str(c) for c in caps if c)})",
        evidence={"compute_capabilities": caps, "architectures": architectures},
        required=False,
        basis="derived",
    )


def check_pci_visibility(ctx: CheckContext) -> CheckResult:
    probe = ctx.data.probe("lspci")
    if probe is None or probe.status == "unknown":
        return make_check(
            check_id="gpu.pci_visibility",
            category="gpu",
            status="unknown",
            message="lspci is unavailable; PCI visibility cannot be compared",
            required=False,
        )
    gpu_classes = {
        "3d controller",
        "vga compatible controller",
        "display controller",
    }
    pci_gpus = [device for device in ctx.data.nvidia_pci_devices if device.device_class.lower() in gpu_classes]
    gpu_count = len(ctx.data.gpus)
    if len(pci_gpus) == gpu_count and gpu_count > 0:
        return make_check(
            check_id="gpu.pci_visibility",
            category="gpu",
            status="ok",
            message=f"lspci sees {len(pci_gpus)} NVIDIA GPU controller(s), matching nvidia-smi",
            evidence={"pci_gpus": len(pci_gpus), "nvidia_smi_gpus": gpu_count},
            required=False,
        )
    if len(pci_gpus) > gpu_count:
        return make_check(
            check_id="gpu.pci_visibility",
            category="gpu",
            status="warning",
            message=(
                f"lspci sees {len(pci_gpus)} NVIDIA GPU controller(s) but nvidia-smi sees "
                f"{gpu_count}; a GPU may be unbound or hidden"
            ),
            remediation="Check dmesg, driver binding, PCIe power, and IOMMU settings.",
            evidence={"pci_gpus": len(pci_gpus), "nvidia_smi_gpus": gpu_count},
            required=False,
        )
    return make_check(
        check_id="gpu.pci_visibility",
        category="gpu",
        status="warning" if gpu_count else "unknown",
        message=(f"lspci sees {len(pci_gpus)} NVIDIA GPU controller(s); nvidia-smi sees {gpu_count}"),
        evidence={"pci_gpus": len(pci_gpus), "nvidia_smi_gpus": gpu_count},
        required=False,
    )


def check_gpu_topology(ctx: CheckContext) -> CheckResult:
    if not ctx.data.gpus:
        return make_check(
            check_id="gpu.topology",
            category="gpu",
            status="unknown",
            message="GPU topology cannot be checked without a detected GPU",
            required=False,
        )
    if not ctx.data.topology_available:
        return make_check(
            check_id="gpu.topology",
            category="gpu",
            status="unknown",
            message="nvidia-smi topology information is unavailable",
            required=False,
        )
    nvlink = sum(1 for gpu in ctx.data.gpus for value in gpu.topology.values() if value.upper().startswith("NV"))
    return make_check(
        check_id="gpu.topology",
        category="gpu",
        status="ok",
        message=(
            f"GPU topology detected with {nvlink} NVLink connection(s)"
            if nvlink
            else "GPU topology detected (PCIe interconnect)"
        ),
        evidence={
            "gpus": len(ctx.data.gpus),
            "nvlink_connections": nvlink,
            "matrix": {gpu.index: gpu.topology for gpu in ctx.data.gpus},
        },
        required=False,
    )


def check_device_nodes(ctx: CheckContext) -> CheckResult:
    if ctx.data.system.os != "linux":
        return make_check(
            check_id="permissions.device_nodes",
            category="permissions",
            status="unknown",
            message="/dev/nvidia* device nodes are only applicable on Linux",
            required=False,
        )
    if not ctx.data.gpus:
        return make_check(
            check_id="permissions.device_nodes",
            category="permissions",
            status="unknown",
            message="device-node presence cannot be checked without a detected GPU",
            required=False,
        )
    nodes = ctx.data.device_nodes
    if not nodes:
        return make_check(
            check_id="permissions.device_nodes",
            category="permissions",
            status="error",
            message="/dev/nvidia* device nodes are missing while GPUs are visible",
            remediation="Reload the NVIDIA driver or reboot; check mknod/udev rules.",
            evidence={"nodes": [], "gpus": len(ctx.data.gpus)},
            required=True,
        )
    return make_check(
        check_id="permissions.device_nodes",
        category="permissions",
        status="ok",
        message=f"{len(nodes)} NVIDIA device node(s) present",
        evidence={"nodes": nodes},
        required=True,
    )


def check_device_access(ctx: CheckContext) -> CheckResult:
    if not ctx.data.device_nodes:
        return make_check(
            check_id="permissions.device_access",
            category="permissions",
            status="unknown",
            message="device-node permissions cannot be checked without device nodes",
            required=False,
        )
    if ctx.data.device_access is True:
        return make_check(
            check_id="permissions.device_access",
            category="permissions",
            status="ok",
            message="current user can read and write the NVIDIA device nodes",
            evidence={"nodes": ctx.data.device_nodes},
            required=False,
        )
    return make_check(
        check_id="permissions.device_access",
        category="permissions",
        status="warning",
        message="current user cannot read and write all NVIDIA device nodes",
        remediation=(
            "Run privileged operations with sudo; for containers, use the NVIDIA runtime "
            "and avoid changing device permissions manually."
        ),
        evidence={"nodes": ctx.data.device_nodes, "access": _fmt_bool(ctx.data.device_access)},
        required=False,
    )


def check_nouveau(ctx: CheckContext) -> CheckResult:
    required = ctx.data.system.os == "linux"
    if ctx.data.nouveau_loaded is True:
        return make_check(
            check_id="driver.nouveau",
            category="driver",
            status="error",
            message="the open-source nouveau driver is loaded and conflicts with NVIDIA",
            remediation=("Blacklist nouveau, rebuild the initramfs, reboot, and verify with 'lsmod | grep nouveau'."),
            evidence={"nouveau_loaded": True},
            required=required,
        )
    if ctx.data.nouveau_loaded is False:
        return make_check(
            check_id="driver.nouveau",
            category="driver",
            status="ok",
            message="nouveau is not loaded",
            evidence={"nouveau_loaded": False},
            required=required,
        )
    return make_check(
        check_id="driver.nouveau",
        category="driver",
        status="unknown",
        message="nouveau module state could not be determined",
        required=required,
    )


def check_driver_packages(ctx: CheckContext) -> CheckResult:
    required = ctx.data.system.os == "linux"
    if not ctx.data.driver_packages_known:
        return make_check(
            check_id="driver.multiple_packages",
            category="driver",
            status="unknown",
            message="installed NVIDIA driver packages could not be enumerated",
            required=False,
        )
    branches = driver_branches(ctx.data.driver_packages)
    packages = [package.name for package in ctx.data.driver_packages]
    if len(branches) > 1:
        return make_check(
            check_id="driver.multiple_packages",
            category="driver",
            status="error",
            message=f"multiple NVIDIA driver branches are installed: {', '.join(sorted(branches))}",
            remediation=(
                "Remove conflicting driver branches, keep one branch matching the kernel "
                "module, and reboot before serving inference."
            ),
            evidence={"branches": sorted(branches), "packages": packages},
            required=required,
        )
    if len(branches) == 1:
        return make_check(
            check_id="driver.multiple_packages",
            category="driver",
            status="ok",
            message=f"one NVIDIA driver branch installed: {next(iter(branches))}",
            evidence={"branches": sorted(branches), "packages": packages},
            required=required,
        )
    if ctx.data.software.driver.installed:
        return make_check(
            check_id="driver.multiple_packages",
            category="driver",
            status="warning",
            message="a driver is loaded but no NVIDIA apt driver metapackage was found",
            remediation=(
                "Record how the driver is managed (NVIDIA .run installer, image, or distribution "
                "package) before upgrading the node."
            ),
            evidence={"packages": packages},
            required=False,
        )
    return make_check(
        check_id="driver.multiple_packages",
        category="driver",
        status="unknown",
        message="no NVIDIA driver package and no loaded driver were detected",
        required=False,
    )


def check_dkms(ctx: CheckContext) -> CheckResult:
    if not ctx.data.dkms_available:
        return make_check(
            check_id="driver.dkms",
            category="driver",
            status="unknown",
            message="DKMS status is unavailable",
            required=False,
        )
    if not ctx.data.dkms_entries:
        return make_check(
            check_id="driver.dkms",
            category="driver",
            status="warning",
            message="no NVIDIA DKMS entries found; kernel upgrades may not rebuild the driver",
            remediation=(
                "Verify how the driver is rebuilt after kernel updates, or install the "
                "distribution DKMS-managed driver package."
            ),
            required=False,
        )
    failed = [entry for entry in ctx.data.dkms_entries if "fail" in entry.state.lower()]
    if failed:
        return make_check(
            check_id="driver.dkms",
            category="driver",
            status="error",
            message=f"{len(failed)} NVIDIA DKMS build(s) failed",
            remediation="Inspect /var/lib/dkms and /var/log/dkms; rebuild against the running kernel.",
            evidence={
                "entries": [
                    {"module": entry.module, "kernel": entry.kernel, "state": entry.state}
                    for entry in ctx.data.dkms_entries
                ]
            },
            required=True,
        )
    return make_check(
        check_id="driver.dkms",
        category="driver",
        status="ok",
        message=f"{len(ctx.data.dkms_entries)} NVIDIA DKMS entr(y/ies) found",
        evidence={
            "entries": [
                {"module": entry.module, "kernel": entry.kernel, "state": entry.state}
                for entry in ctx.data.dkms_entries
            ]
        },
        required=False,
    )


# ---------------------------------------------------------------------------
# Container toolkit and Docker


def _toolkit_required(ctx: CheckContext) -> bool:
    return bool(ctx.data.software.container_toolkit.installed)


def check_toolkit_installed(ctx: CheckContext) -> CheckResult:
    item = ctx.data.software.container_toolkit
    if item.installed:
        return make_check(
            check_id="toolkit.installed",
            category="toolkit",
            status="ok",
            message=f"NVIDIA Container Toolkit {item.version or ''} is installed".strip(),
            evidence={"path": item.path, "version": item.version},
            required=True,
        )
    return make_check(
        check_id="toolkit.installed",
        category="toolkit",
        status="error",
        message="NVIDIA Container Toolkit was not detected",
        remediation=(
            "Install it from the official NVIDIA repository: "
            "https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html"
        ),
        evidence={"path": item.path, "nvidia_ctk_probe": _probe_status(ctx, "nvidia-ctk.version")},
        required=True,
    )


def check_toolkit_configured(ctx: CheckContext) -> CheckResult:
    toolkit = ctx.data.software.container_toolkit
    runtime = ctx.data.software.docker_gpu_runtime
    if not toolkit.installed:
        return make_check(
            check_id="toolkit.configured",
            category="toolkit",
            status="unknown",
            message="toolkit configuration cannot be checked because the toolkit is missing",
            required=False,
        )
    if runtime.installed is True:
        return make_check(
            check_id="toolkit.configured",
            category="toolkit",
            status="ok",
            message="NVIDIA Docker runtime is registered in the Docker configuration",
            evidence={"runtime": runtime.installed, "docker_config": runtime.path},
            required=True,
        )
    if runtime.installed is None:
        return make_check(
            check_id="toolkit.configured",
            category="toolkit",
            status="unknown",
            message="Docker runtime registration could not be verified",
            required=True,
        )
    return make_check(
        check_id="toolkit.configured",
        category="toolkit",
        status="error",
        message="the NVIDIA Docker runtime is not registered",
        remediation="Run 'sudo nvidia-ctk runtime configure --runtime=docker' and restart Docker.",
        evidence={"runtime": runtime.installed, "docker_config": runtime.path},
        required=True,
    )


def check_container_cli(ctx: CheckContext) -> CheckResult:
    toolkit = ctx.data.software.container_toolkit
    probe = ctx.data.probe("nvidia-container-cli.info")
    if not toolkit.installed:
        return make_check(
            check_id="toolkit.container_cli",
            category="toolkit",
            status="unknown",
            message="nvidia-container-cli cannot be checked because the toolkit is missing",
            required=False,
        )
    if probe is None:
        return make_check(
            check_id="toolkit.container_cli",
            category="toolkit",
            status="warning",
            message="nvidia-container-cli was not found; only nvidia-ctk is present",
            remediation="Install the full nvidia-container-toolkit package set.",
            required=False,
        )
    if probe.status == "ok":
        return make_check(
            check_id="toolkit.container_cli",
            category="toolkit",
            status="ok",
            message="nvidia-container-cli info succeeded",
            evidence={"probe": probe.message},
            required=False,
        )
    return make_check(
        check_id="toolkit.container_cli",
        category="toolkit",
        status="warning",
        message=f"nvidia-container-cli info failed: {probe.message}",
        remediation="Inspect the toolkit installation and GPU device visibility.",
        evidence={"probe": probe.message, **_raw(ctx, "nvidia-container-cli.info")},
        required=False,
    )


def check_docker_installed(ctx: CheckContext) -> CheckResult:
    item = ctx.data.software.docker
    if item.installed:
        return make_check(
            check_id="docker.installed",
            category="docker",
            status="ok",
            message=f"Docker {item.version or ''} is installed".strip(),
            evidence={"path": item.path, "version": item.version},
            required=True,
        )
    return make_check(
        check_id="docker.installed",
        category="docker",
        status="error",
        message="Docker was not found",
        remediation="Install Docker Engine from the official Docker repository for Ubuntu.",
        evidence={"path": item.path},
        required=True,
    )


def check_docker_daemon(ctx: CheckContext) -> CheckResult:
    item = ctx.data.software.docker
    json_probe = ctx.data.probe("docker.info.json")
    text_probe = ctx.data.probe("docker.info")
    usable = (json_probe is not None and json_probe.status == "ok") or (
        text_probe is not None and text_probe.status == "ok"
    )
    successful_probe = json_probe if (json_probe and json_probe.status == "ok") else text_probe
    if not item.installed:
        return make_check(
            check_id="docker.daemon",
            category="docker",
            status="unknown",
            message="Docker daemon cannot be checked because Docker is not installed",
            required=False,
        )
    if usable:
        return make_check(
            check_id="docker.daemon",
            category="docker",
            status="ok",
            message="Docker daemon is reachable",
            evidence={
                "probe": successful_probe.id if successful_probe else None,
                "detail": item.detail,
            },
            required=True,
        )
    failure = None
    for probe in (json_probe, text_probe):
        if probe and probe.status == "error":
            failure = probe.message
            break
    return make_check(
        check_id="docker.daemon",
        category="docker",
        status="error",
        message=f"Docker daemon is not reachable: {failure or 'unknown error'}",
        remediation=(
            "Start Docker with 'sudo systemctl enable --now docker'. If access is denied, "
            "use sudo or add the operator to the docker group explicitly."
        ),
        evidence={"failure": failure, **_raw(ctx, "docker.info.json", "docker.info")},
        required=True,
    )


def check_docker_runtime(ctx: CheckContext) -> CheckResult:
    item = ctx.data.software.docker_gpu_runtime
    if not ctx.data.software.docker.installed:
        return make_check(
            check_id="docker.nvidia_runtime",
            category="docker",
            status="unknown",
            message="Docker runtime cannot be checked because Docker is not installed",
            required=False,
        )
    if item.installed is True:
        return make_check(
            check_id="docker.nvidia_runtime",
            category="docker",
            status="ok",
            message="Docker has the NVIDIA runtime registered",
            evidence={"config": item.path, "detail": item.detail},
            required=True,
        )
    if item.installed is None:
        return make_check(
            check_id="docker.nvidia_runtime",
            category="docker",
            status="unknown",
            message="Docker runtime registration could not be verified",
            required=True,
        )
    return make_check(
        check_id="docker.nvidia_runtime",
        category="docker",
        status="error",
        message="Docker does not have the NVIDIA runtime registered",
        remediation="Run 'sudo nvidia-ctk runtime configure --runtime=docker' and restart Docker.",
        evidence={"config": item.path, "detail": item.detail},
        required=True,
    )


# ---------------------------------------------------------------------------
# DCGM


def check_dcgm_installed(ctx: CheckContext) -> CheckResult:
    item = ctx.data.software.dcgm
    if item.installed:
        return make_check(
            check_id="dcgm.installed",
            category="dcgm",
            status="ok",
            message=f"DCGM {item.version or ''} is installed".strip(),
            evidence={"path": item.path, "version": item.version},
            required=False,
        )
    return make_check(
        check_id="dcgm.installed",
        category="dcgm",
        status="warning",
        message="DCGM is not installed; GPU health and Prometheus telemetry are unavailable",
        remediation=(
            "Install DCGM from the NVIDIA package repository: "
            "https://docs.nvidia.com/datacenter/dcgm/latest/installation.html"
        ),
        required=False,
    )


def check_dcgm_service(ctx: CheckContext) -> CheckResult:
    if not ctx.data.software.dcgm.installed:
        return make_check(
            check_id="dcgm.service",
            category="dcgm",
            status="unknown",
            message="nvidia-dcgm service cannot be checked because DCGM is not installed",
            required=False,
        )
    state = ctx.data.dcgm_service_state
    if state == "active":
        return make_check(
            check_id="dcgm.service",
            category="dcgm",
            status="ok",
            message="nvidia-dcgm service is active",
            evidence={"state": state},
            required=False,
        )
    if state in ("inactive", "failed", "activating", "deactivating"):
        return make_check(
            check_id="dcgm.service",
            category="dcgm",
            status="warning",
            message=f"nvidia-dcgm service is {state}",
            remediation="Inspect 'systemctl status nvidia-dcgm' and restart the service.",
            evidence={"state": state},
            required=False,
        )
    return make_check(
        check_id="dcgm.service",
        category="dcgm",
        status="unknown",
        message="nvidia-dcgm service state is unknown",
        required=False,
    )


def check_dcgm_exporter(ctx: CheckContext) -> CheckResult:
    item = ctx.data.software.dcgm_exporter
    process = ctx.data.dcgm_exporter_process
    port = ctx.data.dcgm_exporter_port
    listening = port is True or process is True
    if listening:
        return make_check(
            check_id="dcgm.exporter",
            category="dcgm",
            status="ok",
            message=(
                "DCGM Exporter is running without DCGM installed"
                if not ctx.data.software.dcgm.installed
                else f"DCGM Exporter {item.version or ''} is running".strip()
            ),
            evidence={"process": process, "port_9400": port, "version": item.version},
            required=False,
        )
    if port is False or process is False or item.installed is False:
        return make_check(
            check_id="dcgm.exporter",
            category="dcgm",
            status="warning",
            message="DCGM Exporter is not running on port 9400",
            remediation=(
                "Install the NVIDIA DCGM Exporter package and enable nvidia-dcgm-exporter, "
                "or deploy the official exporter container with --gpus all."
            ),
            evidence={"process": process, "port_9400": port, "installed": item.installed},
            required=False,
        )
    return make_check(
        check_id="dcgm.exporter",
        category="dcgm",
        status="unknown",
        message="DCGM Exporter availability could not be determined",
        required=False,
    )


# ---------------------------------------------------------------------------
# Storage, network, container access


def check_disk_space(ctx: CheckContext) -> CheckResult:
    if not ctx.data.system.disks:
        return make_check(
            check_id="storage.disk_space",
            category="storage",
            status="unknown",
            message="filesystem free space could not be determined",
            required=True,
        )
    mount = ctx.config.spec.thresholds.disk_mount.rstrip("/") or "/"
    selected = None
    for disk in ctx.data.system.disks:
        if disk.mount.rstrip("/") == mount or disk.mount.rstrip("/") == "":
            selected = disk
            break
    if selected is None or selected.available_bytes is None:
        return make_check(
            check_id="storage.disk_space",
            category="storage",
            status="unknown",
            message=f"free space for mount {mount!r} could not be determined",
            evidence={"mount": mount, "disks": [disk.mount for disk in ctx.data.system.disks]},
            required=True,
        )
    threshold = ctx.config.spec.thresholds.min_free_disk_bytes
    if selected.available_bytes < threshold:
        return make_check(
            check_id="storage.disk_space",
            category="storage",
            status="error",
            message=(f"{_gib(selected.available_bytes)} free on {mount}, below the {_gib(threshold)} threshold"),
            remediation="Free disk space or configure a different model/cache location.",
            evidence={
                "mount": selected.mount,
                "available_bytes": selected.available_bytes,
                "threshold_bytes": threshold,
            },
            required=True,
        )
    return make_check(
        check_id="storage.disk_space",
        category="storage",
        status="ok",
        message=f"{_gib(selected.available_bytes)} free on {mount} (threshold {_gib(threshold)})",
        evidence={
            "mount": selected.mount,
            "available_bytes": selected.available_bytes,
            "threshold_bytes": threshold,
        },
        required=True,
    )


def check_memory(ctx: CheckContext) -> CheckResult:
    available = ctx.data.system.memory_available_bytes
    if available is None:
        return make_check(
            check_id="storage.memory",
            category="storage",
            status="unknown",
            message="available host memory could not be determined",
            required=False,
        )
    threshold = ctx.config.spec.thresholds.min_free_memory_bytes
    if available < threshold:
        return make_check(
            check_id="storage.memory",
            category="storage",
            status="warning",
            message=f"{_gib(available)} host memory available, below {_gib(threshold)} threshold",
            remediation="Stop idle workloads or add memory before loading large models.",
            evidence={"available_bytes": available, "threshold_bytes": threshold},
            required=False,
        )
    return make_check(
        check_id="storage.memory",
        category="storage",
        status="ok",
        message=f"{_gib(available)} host memory available (threshold {_gib(threshold)})",
        evidence={"available_bytes": available, "threshold_bytes": threshold},
        required=False,
    )


def check_network(ctx: CheckContext) -> CheckResult:
    interfaces = ctx.data.system.interfaces
    up = [interface for interface in interfaces if interface.state == "up" and interface.name not in ("lo", "lo0")]
    if not interfaces:
        return make_check(
            check_id="network.interfaces",
            category="network",
            status="warning",
            message="network interfaces could not be discovered",
            required=False,
        )
    if not up:
        return make_check(
            check_id="network.interfaces",
            category="network",
            status="warning",
            message="no non-loopback network interface is up",
            evidence={"interfaces": [interface.name for interface in interfaces]},
            required=False,
        )
    return make_check(
        check_id="network.interfaces",
        category="network",
        status="ok",
        message=f"{len(up)} non-loopback interface(s) up: {', '.join(i.name for i in up)}",
        evidence={"interfaces": [{"name": interface.name, "state": interface.state} for interface in interfaces]},
        required=False,
    )


def check_container_gpu_access(ctx: CheckContext) -> CheckResult:
    container = ctx.data.container
    if not container.requested:
        return make_check(
            check_id="container.gpu_access",
            category="container",
            status="unknown",
            message="container GPU access was not verified (pass --container to enable)",
            required=False,
        )
    if container.visible is True:
        host_count = len(ctx.data.gpus)
        if container.gpu_count is not None and host_count and container.gpu_count < host_count:
            return make_check(
                check_id="container.gpu_access",
                category="container",
                status="warning",
                message=(f"container sees {container.gpu_count} of {host_count} GPUs"),
                remediation="Check --gpus selection, NVIDIA_VISIBLE_DEVICES, and MIG configuration.",
                evidence={"image": container.image, "gpu_count": container.gpu_count},
                required=True,
            )
        return make_check(
            check_id="container.gpu_access",
            category="container",
            status="ok",
            message=f"container sees {container.gpu_count or 'the'} NVIDIA GPU(s) via {container.image}",
            evidence={"image": container.image, "gpu_count": container.gpu_count},
            required=True,
        )
    if container.visible is False:
        return make_check(
            check_id="container.gpu_access",
            category="container",
            status="error",
            message=f"container cannot access NVIDIA GPUs: {container.detail}",
            remediation=(
                "Verify the NVIDIA runtime, 'nvidia-ctk runtime configure --runtime=docker', and restart Docker."
            ),
            evidence={"image": container.image, "detail": container.detail},
            required=True,
        )
    return make_check(
        check_id="container.gpu_access",
        category="container",
        status="unknown",
        message=f"container GPU access is unverified: {container.detail or 'no clear result'}",
        remediation=(
            "Pass --container-image with a locally available image containing nvidia-smi; "
            "the probe never pulls images automatically."
        ),
        evidence={"image": container.image, "detail": container.detail},
        required=True,
    )


CHECKS: tuple[CheckSpec, ...] = (
    CheckSpec(
        "os.supported",
        "os",
        check_os_supported,
        description="Host OS is a supported Ubuntu 22.04 or 24.04 LTS release.",
        remediation=(
            "Install Ubuntu 22.04 LTS or 24.04 LTS, or add a distro adapter for this release. "
            "See docs/architecture.md."
        ),
    ),
    CheckSpec(
        "os.architecture",
        "os",
        check_architecture,
        description="CPU architecture is x86_64 or aarch64.",
        remediation="Use x86_64 or aarch64 hardware.",
    ),
    CheckSpec(
        "os.kernel",
        "os",
        check_kernel,
        description="Kernel version meets the Ubuntu LTS 5.15 baseline.",
        remediation="Use the distribution kernel or a supported NVIDIA DKMS build.",
        required=False,
    ),
    CheckSpec(
        "gpu.nvidia_smi",
        "gpu",
        check_nvidia_smi,
        description="nvidia-smi is installed and functional.",
        remediation=(
            "Install a supported NVIDIA data-center driver from the distribution or NVIDIA, "
            "then re-run detect."
        ),
    ),
    CheckSpec(
        "gpu.devices_present",
        "gpu",
        check_gpus_present,
        description="At least one NVIDIA GPU is visible to nvidia-smi.",
        remediation=(
            "Confirm physical GPUs, power, PCI enumeration, and driver binding. "
            "Run 'lspci -D | grep -i nvidia' and 'nvidia-smi -L'."
        ),
    ),
    CheckSpec(
        "gpu.driver_loaded",
        "driver",
        check_driver_loaded,
        description="A loaded NVIDIA driver version is reported.",
        remediation=(
            "Install the NVIDIA driver for this kernel, verify the nvidia kernel module "
            "is loaded, then reboot if required."
        ),
    ),
    CheckSpec(
        "gpu.cuda_reported",
        "cuda",
        check_cuda_reported,
        description="nvidia-smi reports a CUDA compatibility version.",
        remediation="Inspect the nvidia-smi header and driver installation.",
    ),
    CheckSpec(
        "gpu.memory",
        "gpu",
        check_gpu_memory,
        description="GPU memory usage is below the configured threshold.",
        remediation="Stop idle workloads or choose another node before deploying inference.",
        required=False,
    ),
    CheckSpec(
        "gpu.thermal",
        "gpu",
        check_gpu_thermal,
        description="GPU temperatures and power draw are within limits.",
        remediation="Check cooling, airflow, and GPU power configuration.",
        required=False,
    ),
    CheckSpec(
        "gpu.architecture",
        "gpu",
        check_gpu_architecture,
        description="GPU compute capability is Volta (7.0) or newer.",
        remediation="Prefer Volta (7.0) or newer GPUs for modern inference runtimes.",
        required=False,
    ),
    CheckSpec(
        "gpu.pci_visibility",
        "gpu",
        check_pci_visibility,
        description="lspci GPU count matches the nvidia-smi GPU count.",
        remediation="Check dmesg, driver binding, PCIe power, and IOMMU settings.",
        required=False,
    ),
    CheckSpec(
        "gpu.topology",
        "gpu",
        check_gpu_topology,
        description="GPU interconnect topology is available from nvidia-smi.",
        remediation=(
            "Verify that 'nvidia-smi topo -m' succeeds; update the driver if topology "
            "output is unavailable."
        ),
        required=False,
    ),
    CheckSpec(
        "permissions.device_nodes",
        "permissions",
        check_device_nodes,
        description="/dev/nvidia* device nodes exist when GPUs are visible.",
        remediation="Reload the NVIDIA driver or reboot; check mknod/udev rules.",
        condition="Linux with visible GPUs",
    ),
    CheckSpec(
        "permissions.device_access",
        "permissions",
        check_device_access,
        description="Current user can read and write NVIDIA device nodes.",
        remediation=(
            "Run privileged operations with sudo; for containers, use the NVIDIA runtime "
            "and avoid changing device permissions manually."
        ),
        required=False,
    ),
    CheckSpec(
        "driver.nouveau",
        "driver",
        check_nouveau,
        description="The conflicting nouveau driver is not loaded.",
        remediation=(
            "Blacklist nouveau, rebuild the initramfs, reboot, and verify with "
            "'lsmod | grep nouveau'."
        ),
        condition="Linux",
    ),
    CheckSpec(
        "driver.multiple_packages",
        "driver",
        check_driver_packages,
        description="Only one NVIDIA driver branch is installed.",
        remediation=(
            "Remove conflicting driver branches, keep one branch matching the kernel "
            "module, and reboot before serving inference."
        ),
        condition="Linux with a known package inventory",
    ),
    CheckSpec(
        "driver.dkms",
        "driver",
        check_dkms,
        description="DKMS has no failed NVIDIA builds.",
        remediation="Inspect /var/lib/dkms and /var/log/dkms; rebuild against the running kernel.",
        required=False,
    ),
    CheckSpec(
        "toolkit.installed",
        "toolkit",
        check_toolkit_installed,
        description="NVIDIA Container Toolkit is installed.",
        remediation=(
            "Install it from the official NVIDIA repository: "
            "https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html"
        ),
    ),
    CheckSpec(
        "toolkit.configured",
        "toolkit",
        check_toolkit_configured,
        description="NVIDIA Docker runtime is registered in Docker.",
        remediation="Run 'sudo nvidia-ctk runtime configure --runtime=docker' and restart Docker.",
        condition="container toolkit installed",
    ),
    CheckSpec(
        "toolkit.container_cli",
        "toolkit",
        check_container_cli,
        description="nvidia-container-cli can inspect GPU visibility.",
        remediation="Install the full nvidia-container-toolkit package set.",
        required=False,
    ),
    CheckSpec(
        "docker.installed",
        "docker",
        check_docker_installed,
        description="Docker Engine is installed.",
        remediation="Install Docker Engine from the official Docker repository for Ubuntu.",
    ),
    CheckSpec(
        "docker.daemon",
        "docker",
        check_docker_daemon,
        description="Docker daemon is reachable.",
        remediation=(
            "Start Docker with 'sudo systemctl enable --now docker'. If access is denied, "
            "use sudo or add the operator to the docker group explicitly."
        ),
        condition="Docker installed",
    ),
    CheckSpec(
        "docker.nvidia_runtime",
        "docker",
        check_docker_runtime,
        description="Docker has the NVIDIA runtime registered.",
        remediation="Run 'sudo nvidia-ctk runtime configure --runtime=docker' and restart Docker.",
        condition="Docker installed",
    ),
    CheckSpec(
        "dcgm.installed",
        "dcgm",
        check_dcgm_installed,
        description="NVIDIA DCGM is installed for GPU health telemetry.",
        remediation=(
            "Install DCGM from the NVIDIA package repository: "
            "https://docs.nvidia.com/datacenter/dcgm/latest/installation.html"
        ),
        required=False,
    ),
    CheckSpec(
        "dcgm.service",
        "dcgm",
        check_dcgm_service,
        description="nvidia-dcgm service is active.",
        remediation="Inspect 'systemctl status nvidia-dcgm' and restart the service.",
        required=False,
    ),
    CheckSpec(
        "dcgm.exporter",
        "dcgm",
        check_dcgm_exporter,
        description="DCGM Exporter is listening on port 9400.",
        remediation=(
            "Install the NVIDIA DCGM Exporter package and enable nvidia-dcgm-exporter, "
            "or deploy the official exporter container with --gpus all."
        ),
        required=False,
    ),
    CheckSpec(
        "storage.disk_space",
        "storage",
        check_disk_space,
        description="Free space on the configured mount meets the threshold.",
        remediation="Free disk space or configure a different model/cache location.",
    ),
    CheckSpec(
        "storage.memory",
        "storage",
        check_memory,
        description="Available host memory meets the threshold.",
        remediation="Stop idle workloads or add memory before loading large models.",
        required=False,
    ),
    CheckSpec(
        "network.interfaces",
        "network",
        check_network,
        description="At least one non-loopback network interface is up.",
        remediation="Bring up a non-loopback network interface and verify its configuration.",
        required=False,
    ),
    CheckSpec(
        "container.gpu_access",
        "container",
        check_container_gpu_access,
        description="A local container can see NVIDIA GPUs.",
        remediation=(
            "Verify the NVIDIA runtime, run 'nvidia-ctk runtime configure --runtime=docker', "
            "and restart Docker. Pass a local image containing nvidia-smi; images are never "
            "pulled automatically."
        ),
        condition="--container requested",
    ),
)


def check_categories() -> tuple[str, ...]:
    """Return every category in the registry, sorted deterministically."""

    return tuple(sorted({spec.category for spec in CHECKS}))


def check_catalogue(category: str | None = None) -> list[CheckCatalogueEntry]:
    """Return check metadata ordered by category and stable check ID.

    This only reads :data:`CHECKS`; it never constructs a context or probes the
    host. Callers are responsible for rejecting unknown categories.
    """

    specs = sorted(CHECKS, key=lambda spec: (spec.category, spec.id))
    normalized = category.strip().lower() if category else None
    if normalized is not None:
        specs = [spec for spec in specs if spec.category == normalized]
    return [spec.catalogue_entry() for spec in specs]


def run_checks(ctx: CheckContext) -> list[CheckResult]:
    return [spec.function(ctx) for spec in CHECKS]


def checks_as_json(checks: list[CheckResult]) -> str:
    return json.dumps([check.model_dump(mode="json") for check in checks], indent=2)


def software_item_installed(item: SoftwareItem) -> bool:
    return item.installed is True
