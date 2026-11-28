"""Host operating-system, CPU, memory, disk, and network discovery."""

from __future__ import annotations

import os
import socket
from typing import Any

from gpu_node_bootstrap.discovery.parsing import (
    CpuInfo,
    ParseError,
    parse_df_b1,
    parse_df_k,
    parse_ifconfig,
    parse_ip_addr_json,
    parse_lscpu,
    parse_meminfo,
)
from gpu_node_bootstrap.discovery.probes import ProbeLog
from gpu_node_bootstrap.domain.models import DiskInfo, InterfaceInfo, SystemInfo
from gpu_node_bootstrap.platform.distro import (
    DistroInfo,
    adapter_for,
    normalize_arch,
    parse_os_release,
)
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.platform.runner import CommandRunner

PROBE_ENV = {"LC_ALL": "C", "LANG": "C"}

_PSEUDO_FILESYSTEMS = {"tmpfs", "devtmpfs", "udev", "shm", "none", "map", "proc", "sysfs"}


def _read_first(fs: FileSystem, paths: tuple[str, ...]) -> str | None:
    for path in paths:
        if fs.exists(path):
            content = fs.read_text(path)
            if content:
                return content
    return None


def _hostname(runner: CommandRunner, probes: ProbeLog, timeout: float) -> str:
    result = probes.run(runner, "hostname", ["hostname"], timeout=timeout, env=PROBE_ENV)
    if result.ok and result.stdout.strip():
        return result.stdout.strip()
    return socket.gethostname()


def _uname(runner: CommandRunner, probes: ProbeLog, key: str, timeout: float) -> str | None:
    result = probes.run(runner, f"uname.{key}", ["uname", f"-{key}"], timeout=timeout, env=PROBE_ENV)
    if result.ok and result.stdout.strip():
        return result.stdout.strip()
    return None


def _darwin_sysctl(runner: CommandRunner, key: str, probes: ProbeLog, timeout: float) -> str | None:
    result = probes.run(runner, f"sysctl.{key}", ["sysctl", "-n", key], timeout=timeout, env=PROBE_ENV)
    if result.ok and result.stdout.strip():
        return result.stdout.strip()
    return None


def probe_system(
    runner: CommandRunner,
    fs: FileSystem,
    probes: ProbeLog,
    *,
    timeout: float = 10.0,
) -> SystemInfo:
    uname_s = _uname(runner, probes, "s", timeout)
    kernel = _uname(runner, probes, "r", timeout)
    machine = _uname(runner, probes, "m", timeout)
    os_name = _normalize_os(uname_s)
    architecture = normalize_arch(machine)

    release_text = _read_first(fs, ("/etc/os-release", "/usr/lib/os-release"))
    release = parse_os_release(release_text) if release_text else {}
    distro_id = release.get("ID", "unknown")
    distro_version = release.get("VERSION_ID")
    codename = release.get("VERSION_CODENAME") or release.get("UBUNTU_CODENAME")
    adapter = adapter_for(
        DistroInfo(
            id=distro_id,
            name=release.get("NAME", distro_id.title()),
            version_id=distro_version,
            codename=codename,
            arch=architecture,
        )
    )
    supported_os = adapter.support().status == "ok"

    cpu = _probe_cpu(runner, probes, timeout, os_name)
    if cpu.architecture:
        architecture = normalize_arch(cpu.architecture)

    memory_total, memory_available = _probe_memory(runner, fs, probes, timeout, os_name)
    disks = _probe_disks(runner, probes, timeout)
    interfaces = _probe_interfaces(runner, probes, timeout)

    return SystemInfo(
        os=os_name,
        distro=distro_id,
        version=distro_version,
        codename=codename,
        kernel=kernel,
        architecture=architecture,
        cpu_model=cpu.model or release.get("PRETTY_NAME"),
        cpu_count=cpu.count,
        memory_bytes=memory_total,
        memory_available_bytes=memory_available,
        disks=disks,
        interfaces=interfaces,
        supported_os=supported_os,
    )


def _normalize_os(uname_s: str | None) -> str:
    value = (uname_s or platform_system()).strip().lower()
    return value if value else "unknown"


def platform_system() -> str:  # pragma: no cover - trivial fallback
    import platform

    return platform.system()


def _probe_cpu(runner: CommandRunner, probes: ProbeLog, timeout: float, os_name: str) -> CpuInfo:
    result = probes.run(runner, "lscpu", ["lscpu"], timeout=timeout, env=PROBE_ENV)
    if result.ok and result.stdout:
        try:
            info = parse_lscpu(result.stdout)
        except ParseError:
            info = CpuInfo()
    else:
        info = CpuInfo()
    if info.model is None and os_name == "darwin":
        info = CpuInfo(
            model=_darwin_sysctl(runner, "machdep.cpu.brand_string", probes, timeout)
            or _darwin_sysctl(runner, "hw.model", probes, timeout),
            count=info.count,
            architecture=info.architecture,
        )
    if info.count is None:
        count = os.cpu_count()
        info = CpuInfo(model=info.model, count=count, architecture=info.architecture)
    return info


def _probe_memory(
    runner: CommandRunner,
    fs: FileSystem,
    probes: ProbeLog,
    timeout: float,
    os_name: str,
) -> tuple[int | None, int | None]:
    meminfo = fs.read_text("/proc/meminfo")
    if meminfo:
        total, available = parse_meminfo(meminfo)
        if total:
            return total, available
    if os_name == "darwin":
        raw = _darwin_sysctl(runner, "hw.memsize", probes, timeout)
        if raw:
            try:
                return int(raw), None
            except ValueError:
                pass
    psutil = _optional_psutil()
    if psutil is not None:
        try:
            memory = psutil.virtual_memory()
            return int(memory.total), int(memory.available)
        except (AttributeError, OSError, ValueError):
            pass
    return None, None


def _optional_psutil() -> Any | None:
    """Return the optional psutil module when the [system] extra is installed."""

    try:
        import psutil
    except ImportError:
        return None
    return psutil


def _probe_disks(runner: CommandRunner, probes: ProbeLog, timeout: float) -> list[DiskInfo]:
    result = probes.run(runner, "df.b1", ["df", "-B1"], timeout=timeout, env=PROBE_ENV)
    disks: list[DiskInfo] = []
    if result.ok:
        try:
            disks = parse_df_b1(result.stdout)
        except ParseError:
            disks = []
    if not disks:
        fallback = probes.run(runner, "df.k", ["df", "-k"], timeout=timeout, env=PROBE_ENV)
        if fallback.ok:
            try:
                disks = parse_df_k(fallback.stdout)
            except ParseError:
                disks = []
    if not disks:
        psutil = _optional_psutil()
        if psutil is not None:
            try:
                for partition in psutil.disk_partitions(all=False):
                    usage = psutil.disk_usage(partition.mountpoint)
                    disks.append(
                        DiskInfo(
                            filesystem=partition.device,
                            mount=partition.mountpoint,
                            total_bytes=int(usage.total),
                            used_bytes=int(usage.used),
                            available_bytes=int(usage.free),
                            percent_used=float(usage.percent),
                        )
                    )
            except (AttributeError, OSError, ValueError):
                disks = []
    return [disk for disk in disks if disk.filesystem.lower() not in _PSEUDO_FILESYSTEMS]


def _probe_interfaces(runner: CommandRunner, probes: ProbeLog, timeout: float) -> list[InterfaceInfo]:
    result = probes.run(runner, "ip.addr", ["ip", "-j", "addr", "show"], timeout=timeout, env=PROBE_ENV)
    if result.ok and result.stdout.strip():
        try:
            parsed = parse_ip_addr_json(result.stdout)
            if parsed:
                return parsed
        except ParseError as exc:
            probes.parse_failure("ip.addr", str(exc))
    fallback = probes.run(runner, "ifconfig", ["ifconfig", "-a"], timeout=timeout, env=PROBE_ENV)
    if fallback.ok and fallback.stdout:
        try:
            parsed = parse_ifconfig(fallback.stdout)
            if parsed:
                return parsed
        except ParseError:
            pass
    psutil = _optional_psutil()
    if psutil is not None:
        try:
            stats = psutil.net_if_stats()
            addresses = psutil.net_if_addrs()
            interfaces: list[InterfaceInfo] = []
            for name, stat in stats.items():
                family_values = addresses.get(name, [])
                local_addresses = [str(item.address) for item in family_values if getattr(item, "address", None)]
                mac = next(
                    (
                        str(item.address)
                        for item in family_values
                        if int(getattr(item, "family", -1)) == getattr(psutil, "AF_LINK", -2)
                    ),
                    None,
                )
                interfaces.append(
                    InterfaceInfo(
                        name=name,
                        state="up" if getattr(stat, "isup", False) else "down",
                        addresses=local_addresses,
                        mac=mac,
                        mtu=getattr(stat, "mtu", None),
                    )
                )
            if interfaces:
                return sorted(interfaces, key=lambda item: item.name)
        except (AttributeError, OSError, ValueError):
            pass
    return []


def kernel_command_available(runner: CommandRunner) -> bool:
    return runner.which("uname") is not None
