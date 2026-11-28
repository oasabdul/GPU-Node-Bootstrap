"""Driver-package, nouveau, DKMS, and device-node discovery."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from gpu_node_bootstrap.discovery.parsing import (
    ParseError,
    installed_packages,
    parse_dkms_status,
    parse_dpkg_query,
    parse_lsmod,
)
from gpu_node_bootstrap.discovery.probes import ProbeLog
from gpu_node_bootstrap.discovery.system import PROBE_ENV
from gpu_node_bootstrap.domain.models import DkmsEntry, DriverPackageInfo
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.platform.runner import CommandRunner


@dataclass
class DriverState:
    packages: list[DriverPackageInfo] = field(default_factory=list)
    packages_known: bool = False
    nouveau_loaded: bool | None = None
    dkms_available: bool = False
    dkms_entries: list[DkmsEntry] = field(default_factory=list)
    device_nodes: list[str] = field(default_factory=list)
    device_access: bool | None = None


def probe_driver_state(
    runner: CommandRunner,
    fs: FileSystem,
    probes: ProbeLog,
    *,
    timeout: float = 10.0,
    check_devices: bool = True,
) -> DriverState:
    state = DriverState()
    packages_result = probes.run(
        runner,
        "dpkg.nvidia",
        [
            "dpkg-query",
            "-W",
            "-f=${Package}\t${Version}\t${db:Status-Abbrev}\n",
            "nvidia-driver-*",
            "cuda-drivers*",
            "nvidia-dkms-*",
        ],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if packages_result.ok and packages_result.stdout.strip():
        state.packages_known = True
        try:
            state.packages = installed_packages(parse_dpkg_query(packages_result.stdout))
        except ParseError:
            state.packages_known = False
    elif packages_result.returncode == 1:
        # dpkg-query exits 1 when no package matches; the package database is readable.
        state.packages_known = True

    lsmod = probes.run(
        runner,
        "lsmod",
        ["lsmod"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    nouveau_sysfs = fs.exists("/sys/module/nouveau")
    if lsmod.ok:
        modules = parse_lsmod(lsmod.stdout)
        state.nouveau_loaded = "nouveau" in modules or nouveau_sysfs
    elif lsmod.error and "command not found" not in (lsmod.error or ""):
        state.nouveau_loaded = True if nouveau_sysfs else None
    else:
        state.nouveau_loaded = True if nouveau_sysfs else None

    dkms = probes.run(
        runner,
        "dkms.status",
        ["dkms", "status"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if dkms.ok:
        state.dkms_available = True
        try:
            state.dkms_entries = [
                DkmsEntry(
                    module=entry["module"] or "unknown",
                    version=entry["version"],
                    kernel=entry["kernel"],
                    state=entry["state"] or "unknown",
                )
                for entry in parse_dkms_status(dkms.stdout)
                if entry["module"] and "nvidia" in (entry["module"] or "").lower()
            ]
        except ParseError:
            state.dkms_entries = []
    elif dkms.returncode == 1 and not dkms.error:
        state.dkms_available = True

    if check_devices:
        state.device_nodes = sorted(fs.glob("/dev/nvidia*"))
        if state.device_nodes:
            state.device_access = all(fs.access(node, os.R_OK | os.W_OK) for node in state.device_nodes)
    return state
