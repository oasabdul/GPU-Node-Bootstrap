"""Pure parsers for subprocess and procfs outputs.

Everything here is deterministic and fixture-tested. Parsers raise
:class:`ParseError` only for data that cannot be trusted; callers convert that
into an ``error`` probe instead of a traceback.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from typing import Literal

from gpu_node_bootstrap.domain.models import (
    DiskInfo,
    DriverPackageInfo,
    GpuInfo,
    InterfaceInfo,
    PciDevice,
)

_MISSING_VALUES = {
    "",
    "n/a",
    "na",
    "[n/a]",
    "[not supported]",
    "not supported",
    "[unknown error]",
    "unknown",
    "none",
    "disabled",
}


class ParseError(ValueError):
    """Command output did not match a documented format."""


@dataclass(frozen=True)
class CpuInfo:
    model: str | None = None
    count: int | None = None
    architecture: str | None = None


@dataclass(frozen=True)
class NvidiaSmiHeader:
    smi_version: str | None = None
    driver_version: str | None = None
    cuda_version: str | None = None


@dataclass(frozen=True)
class NvidiaSmiListing:
    gpus: list[tuple[int, str, str | None]] = field(default_factory=list)
    mig_devices: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DockerInfoSnapshot:
    version: str | None = None
    runtimes: dict[str, str | None] = field(default_factory=dict)
    default_runtime: str | None = None
    driver: str | None = None

    def runtime_names(self) -> list[str]:
        return sorted(self.runtimes)


@dataclass(frozen=True)
class UbuntuDriverRecommendation:
    drivers: list[str] = field(default_factory=list)
    recommended: str | None = None


def _clean(value: str) -> str | None:
    cleaned = value.strip().strip('"')
    if cleaned.lower() in _MISSING_VALUES:
        return None
    return cleaned or None


def parse_float(value: str | None) -> float | None:
    cleaned = _clean(value or "")
    if cleaned is None:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_int(value: str | None) -> int | None:
    cleaned = _clean(value or "")
    if cleaned is None:
        return None
    try:
        return int(float(cleaned))
    except ValueError:
        return None


def architecture_for_compute_capability(compute_cap: str | None) -> str | None:
    if not compute_cap:
        return None
    match = re.match(r"^(\d+)\.(\d+)", compute_cap.strip())
    if not match:
        return None
    major, minor = int(match.group(1)), int(match.group(2))
    if major >= 12:
        return "Blackwell"
    if major == 10:
        return "Blackwell"
    if major == 9:
        return "Hopper"
    if (major, minor) == (8, 9):
        return "Ada Lovelace"
    if major == 8:
        return "Ampere"
    if major == 7 and minor == 5:
        return "Turing"
    if major == 7:
        return "Volta"
    if major == 6:
        return "Pascal"
    if major == 5:
        return "Maxwell"
    return "Unknown"


def parse_nvidia_smi_query_csv(text: str) -> list[GpuInfo]:
    """Parse the 12-column ``--query-gpu`` CSV used by discovery."""

    gpus: list[GpuInfo] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        row = next(csv.reader(io.StringIO(raw_line), skipinitialspace=True), [])
        row = [field.strip() for field in row]
        if len(row) != 12:
            raise ParseError(f"nvidia-smi CSV row {line_number} has {len(row)} fields, expected 12")
        (
            name,
            uuid,
            pci_bus_id,
            memory_total_mib,
            memory_used_mib,
            utilization,
            temperature,
            power_draw,
            power_limit,
            power_max,
            driver_version,
            compute_cap,
        ) = row
        total_mib = parse_int(memory_total_mib)
        used_mib = parse_int(memory_used_mib)
        gpus.append(
            GpuInfo(
                index=len(gpus),
                name=_clean(name) or "Unknown NVIDIA GPU",
                uuid=_clean(uuid),
                pci_bus_id=_clean(pci_bus_id),
                memory_total_bytes=total_mib * 1024**2 if total_mib is not None else None,
                memory_used_bytes=used_mib * 1024**2 if used_mib is not None else None,
                utilization_percent=parse_float(utilization),
                temperature_c=parse_float(temperature),
                power_draw_w=parse_float(power_draw),
                power_limit_w=parse_float(power_limit),
                power_max_w=parse_float(power_max),
                driver_version=_clean(driver_version),
                compute_capability=_clean(compute_cap),
                architecture=architecture_for_compute_capability(_clean(compute_cap)),
            )
        )
    return gpus


def parse_nvidia_smi_header(text: str) -> NvidiaSmiHeader:
    smi = re.search(r"NVIDIA-SMI\s+([0-9][0-9A-Za-z.\-]*)", text)
    driver = re.search(r"Driver Version:\s*([0-9][0-9A-Za-z.\-]*)", text)
    cuda = re.search(r"CUDA Version:\s*([0-9][0-9A-Za-z.\-]*)", text)
    return NvidiaSmiHeader(
        smi_version=smi.group(1) if smi else None,
        driver_version=driver.group(1) if driver else None,
        cuda_version=cuda.group(1) if cuda else None,
    )


def parse_nvidia_smi_version(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        cleaned = _clean(value)
        if cleaned:
            values[key] = cleaned
    header = parse_nvidia_smi_header(text)
    if header.smi_version:
        values.setdefault("NVIDIA-SMI version", header.smi_version)
    if header.driver_version:
        values.setdefault("Driver Version", header.driver_version)
    if header.cuda_version:
        values.setdefault("CUDA Version", header.cuda_version)
    return values


def parse_nvidia_smi_listing(text: str) -> NvidiaSmiListing:
    gpus: list[tuple[int, str, str | None]] = []
    mig_devices: list[str] = []
    gpu_pattern = re.compile(r"^GPU\s+(\d+):\s*(.*?)\s*(?:\(UUID:\s*([^)]+)\))?\s*$")
    mig_pattern = re.compile(r"^MIG\s+(.+?)\s*(?:\(UUID:\s*([^)]+)\))?\s*$")
    for line in text.splitlines():
        stripped = line.strip()
        match = gpu_pattern.match(stripped)
        if match:
            gpus.append((int(match.group(1)), match.group(2).strip(), match.group(3)))
            continue
        mig_match = mig_pattern.match(stripped)
        if mig_match:
            mig_devices.append(mig_match.group(1).strip())
    return NvidiaSmiListing(gpus=gpus, mig_devices=mig_devices)


def parse_topology(text: str) -> dict[str, dict[str, str]]:
    """Return a GPU-to-GPU topology matrix, preserving only GPU columns."""

    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    header_index: int | None = None
    gpu_columns: list[str] = []
    for index, line in enumerate(lines):
        tokens = line.split()
        if tokens and tokens[0] == "GPU0":
            header_index = index
            gpu_columns = [token for token in tokens if re.match(r"^GPU\d+$", token)]
            break
    if header_index is None or not gpu_columns:
        return {}
    matrix: dict[str, dict[str, str]] = {}
    for line in lines[header_index + 1 :]:
        tokens = line.split()
        if not tokens or not re.match(r"^GPU\d+$", tokens[0]):
            continue
        row = tokens[0]
        cells = tokens[1 : 1 + len(gpu_columns)]
        matrix[row] = {column: value for column, value in zip(gpu_columns, cells, strict=False)}
    return matrix


def parse_lspci(text: str) -> list[PciDevice]:
    devices: list[PciDevice] = []
    pattern = re.compile(r"^([0-9a-fA-F]{4,8}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-9a-fA-F])\s+(.+)$")
    ids = re.compile(r"\[([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\]")
    for line in text.splitlines():
        if "nvidia" not in line.lower():
            continue
        match = pattern.match(line.strip())
        if not match:
            continue
        address, rest = match.group(1), match.group(2)
        if ": " in rest:
            device_class, description = rest.split(": ", 1)
        else:
            device_class, description = "unknown", rest
        vendor_device = ids.search(description)
        devices.append(
            PciDevice(
                address=address,
                device_class=device_class.strip(),
                description=description.strip(),
                vendor_id=vendor_device.group(1) if vendor_device else None,
                device_id=vendor_device.group(2) if vendor_device else None,
            )
        )
    return devices


def parse_proc_driver_version(text: str) -> str | None:
    patterns = (
        r"Kernel Module\s+([0-9][0-9A-Za-z.\-]*)",
        r"NVRM version:.*?\s([0-9]+\.[0-9]+(?:\.[0-9]+)?)",
        r"Driver Version:\s*([0-9][0-9A-Za-z.\-]*)",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def parse_proc_gpu_information(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        if key.strip() and value.strip():
            values[key.strip()] = value.strip()
    return values


def parse_meminfo(text: str) -> tuple[int | None, int | None]:
    values: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, raw = line.split(":", 1)
        match = re.match(r"\s*(\d+)\s*(?:kB)?", raw)
        if match:
            values[key.strip()] = int(match.group(1)) * 1024
    total = values.get("MemTotal")
    available = values.get("MemAvailable") or values.get("MemFree")
    return total, available


def parse_lscpu(text: str) -> CpuInfo:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        values[key.strip()] = value.strip()
    count = None
    for key in ("CPU(s)", "CPU(s) scaling MHz"):
        if key in values:
            match = re.search(r"\d+", values[key])
            if match:
                count = int(match.group(0))
                break
    return CpuInfo(
        model=values.get("Model name") or values.get("Hardware") or None,
        count=count,
        architecture=values.get("Architecture") or None,
    )


def parse_df_b1(text: str) -> list[DiskInfo]:
    disks: list[DiskInfo] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.lower().startswith("filesystem"):
            continue
        fields = stripped.split()
        if len(fields) < 6:
            continue
        filesystem = fields[0]
        total = parse_int(fields[1])
        used = parse_int(fields[2])
        available = parse_int(fields[3])
        percent = parse_float(fields[4].rstrip("%"))
        mount = " ".join(fields[5:])
        disks.append(
            DiskInfo(
                filesystem=filesystem,
                mount=mount,
                total_bytes=total,
                used_bytes=used,
                available_bytes=available,
                percent_used=percent,
            )
        )
    return disks


def parse_df_k(text: str) -> list[DiskInfo]:
    """Fallback for hosts whose df lacks ``-B1`` (notably macOS)."""

    disks: list[DiskInfo] = []
    mount_index = 5
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        fields = stripped.split()
        if fields[0].lower() == "filesystem":
            # macOS adds inode columns before "Mounted on"; Linux does not.
            mount_index = 8 if any("%iused" in field for field in fields) else 5
            continue
        if len(fields) <= mount_index:
            continue
        filesystem = fields[0]
        total = parse_int(fields[1])
        used = parse_int(fields[2])
        available = parse_int(fields[3])
        if total is None or used is None or available is None:
            continue
        mount = " ".join(fields[mount_index:])
        disks.append(
            DiskInfo(
                filesystem=filesystem,
                mount=mount,
                total_bytes=total * 1024,
                used_bytes=used * 1024,
                available_bytes=available * 1024,
                percent_used=round(used / total * 100, 1) if total else None,
            )
        )
    return disks


def parse_ip_addr_json(text: str) -> list[InterfaceInfo]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParseError(f"invalid ip -j addr JSON: {exc}") from exc
    if not isinstance(data, list):
        raise ParseError("ip -j addr JSON must be a list")
    interfaces: list[InterfaceInfo] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = item.get("ifname")
        if not isinstance(name, str):
            continue
        operstate = str(item.get("operstate", "")).lower()
        state: Literal["up", "down", "unknown"] = "up" if operstate == "up" else "down" if operstate else "unknown"
        addresses: list[str] = []
        for address in item.get("addr_info") or []:
            if isinstance(address, dict) and isinstance(address.get("local"), str):
                addresses.append(address["local"])
        interfaces.append(
            InterfaceInfo(
                name=name,
                state=state,
                addresses=addresses,
                mac=item.get("address") if isinstance(item.get("address"), str) else None,
                mtu=item.get("mtu") if isinstance(item.get("mtu"), int) else None,
            )
        )
    return interfaces


def parse_ifconfig(text: str) -> list[InterfaceInfo]:
    interfaces: list[InterfaceInfo] = []
    current: InterfaceInfo | None = None
    for line in text.splitlines():
        if line and not line[0].isspace():
            name_part, _, rest = line.partition(":")
            if not name_part:
                continue
            state: Literal["up", "down", "unknown"] = (
                "up" if re.search(r"(?:<[^>]*\bUP\b|flags=\S*UP)", line) else "down"
            )
            mtu_match = re.search(r"\bmtu\s+(\d+)", rest)
            mac_match = re.search(r"\b(?:ether|lladdr)\s+([0-9a-fA-F:]{11,})", line)
            current = InterfaceInfo(
                name=name_part.strip(),
                state=state,
                mac=mac_match.group(1) if mac_match else None,
                mtu=int(mtu_match.group(1)) if mtu_match else None,
            )
            interfaces.append(current)
            continue
        if current is None:
            continue
        ether = re.match(r"\s+(?:ether|lladdr)\s+([0-9a-fA-F:]{11,})", line)
        if ether and current.mac is None:
            current.mac = ether.group(1)
        inet = re.match(r"\s+inet\s+(?:addr:)?([0-9a-fA-F:.]+)", line)
        inet6 = re.match(r"\s+inet6\s+(?:addr:\s*)?([0-9a-fA-F:.%]+)", line)
        if inet:
            current.addresses.append(inet.group(1))
        elif inet6:
            current.addresses.append(inet6.group(1))
    return interfaces


def parse_docker_info_json(text: str) -> DockerInfoSnapshot:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParseError(f"invalid docker info JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ParseError("docker info JSON must be an object")
    runtimes_raw = data.get("Runtimes") or {}
    runtimes: dict[str, str | None] = {}
    if isinstance(runtimes_raw, dict):
        for name, value in runtimes_raw.items():
            path = value.get("path") if isinstance(value, dict) else None
            runtimes[str(name)] = path if isinstance(path, str) else None
    return DockerInfoSnapshot(
        version=data.get("ServerVersion") if isinstance(data.get("ServerVersion"), str) else None,
        runtimes=runtimes,
        default_runtime=(data.get("DefaultRuntime") if isinstance(data.get("DefaultRuntime"), str) else None),
        driver=data.get("Driver") if isinstance(data.get("Driver"), str) else None,
    )


def parse_docker_info_text(text: str) -> DockerInfoSnapshot:
    version = None
    runtime_names: list[str] = []
    default_runtime = None
    driver = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Server Version:"):
            version = stripped.split(":", 1)[1].strip() or None
        elif stripped.startswith("Runtimes:"):
            runtime_names = stripped.split(":", 1)[1].split()
        elif stripped.startswith("Default Runtime:"):
            default_runtime = stripped.split(":", 1)[1].strip() or None
        elif stripped.startswith("Storage Driver:"):
            driver = stripped.split(":", 1)[1].strip() or None
    return DockerInfoSnapshot(
        version=version,
        runtimes={name: None for name in runtime_names},
        default_runtime=default_runtime,
        driver=driver,
    )


def parse_docker_version_json(text: str) -> str | None:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParseError(f"invalid docker version JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ParseError("docker version JSON must be an object")
    server = data.get("Server")
    if isinstance(server, dict) and isinstance(server.get("Version"), str):
        return server["Version"]
    client = data.get("Client")
    if isinstance(client, dict) and isinstance(client.get("Version"), str):
        return client["Version"]
    return None


def parse_docker_version_text(text: str) -> str | None:
    section = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Server:"):
            section = "server"
            if "Engine" in stripped and "Version:" in stripped:
                return stripped.split("Version:", 1)[1].strip()
        elif stripped.startswith("Client:"):
            section = "client"
        elif stripped.startswith("Version:") and section == "server":
            return stripped.split(":", 1)[1].strip() or None
    for line in text.splitlines():
        if line.strip().startswith("Version:"):
            return line.split(":", 1)[1].strip() or None
    return None


def parse_version_from_text(text: str, label: str | None = None) -> str | None:
    if label:
        match = re.search(rf"{re.escape(label)}[^0-9]*([0-9]+(?:\.[0-9]+)+)", text, re.I)
        if match:
            return match.group(1)
    match = re.search(r"\b([0-9]+\.[0-9]+\.[0-9]+)\b", text)
    return match.group(1) if match else None


def parse_container_cli_info(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        if key.strip() and value.strip():
            values[key.strip()] = value.strip()
    return values


def parse_dcgmi_discovery(text: str) -> int | None:
    match = re.search(r"(\d+)\s+GPUs?\s+found", text, re.I)
    if match:
        return int(match.group(1))
    if re.search(r"no\s+gpus?\s+found", text, re.I):
        return 0
    return None


def parse_systemctl_active(text: str) -> str:
    state = text.strip().lower()
    return state if state in {"active", "inactive", "failed", "activating", "deactivating"} else "unknown"


def parse_lsmod(text: str) -> list[str]:
    modules: list[str] = []
    for line in text.splitlines():
        fields = line.split()
        if not fields or fields[0].lower() == "module":
            continue
        modules.append(fields[0])
    return modules


def parse_dpkg_query(text: str) -> list[DriverPackageInfo]:
    packages: list[DriverPackageInfo] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split("\t")
        if len(fields) < 3:
            fields = line.split(None, 2)
        if len(fields) < 3:
            continue
        name, version, status = fields[0], fields[1], fields[2].strip()
        packages.append(DriverPackageInfo(name=name, version=version or None, status=status))
    return packages


def installed_packages(packages: list[DriverPackageInfo]) -> list[DriverPackageInfo]:
    return [package for package in packages if package.status and package.status.startswith("ii")]


def parse_dkms_status(text: str) -> list[dict[str, str | None]]:
    entries: list[dict[str, str | None]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or ":" not in stripped:
            continue
        left, state = stripped.rsplit(":", 1)
        parts = [part.strip() for part in left.split(",")]
        if len(parts) < 2:
            continue
        module_version = parts[0]
        if "/" in module_version:
            module, version = module_version.split("/", 1)
        else:
            module, version = module_version, None
        entries.append(
            {
                "module": module,
                "version": version,
                "kernel": parts[1] if len(parts) > 1 else None,
                "state": state.strip().split()[0] if state.strip() else "unknown",
            }
        )
    return entries


def driver_branches(packages: list[DriverPackageInfo]) -> dict[str, list[str]]:
    branches: dict[str, list[str]] = {}
    pattern = re.compile(r"^(?:nvidia-driver|cuda-drivers|nvidia-dkms)-(\d+)(?:-server|-open)?$")
    for package in packages:
        match = pattern.match(package.name)
        if match:
            branches.setdefault(match.group(1), []).append(package.name)
    return branches


def parse_ubuntu_drivers(text: str) -> UbuntuDriverRecommendation:
    drivers: list[str] = []
    recommended: str | None = None
    for line in text.splitlines():
        match = re.search(r"\bdriver\s*:\s*(\S+)", line, re.I)
        if not match:
            continue
        driver = match.group(1).strip()
        drivers.append(driver)
        if "recommended" in line.lower() and recommended is None:
            recommended = driver
    return UbuntuDriverRecommendation(drivers=drivers, recommended=recommended)


def parse_apt_cache_policy(text: str) -> str | None:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Candidate:"):
            value = stripped.split(":", 1)[1].strip()
            return None if value in {"", "(none)"} else value
    return None


def port_is_listening(text: str, port: int) -> bool:
    pattern = re.compile(rf":{port}(?:\s|,|$)")
    return bool(pattern.search(text))


def parse_pgrep_output(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def select_local_nvidia_image(images: list[str]) -> str | None:
    """Prefer a small NVIDIA CUDA base image already present locally."""

    candidates = []
    for image in images:
        if not image or "<none>" in image:
            continue
        repository = image.split(":")[0].lower()
        if (
            "nvidia/cuda" in repository
            or repository.startswith("nvcr.io/nvidia/")
            or (repository.startswith("nvidia/"))
        ):
            candidates.append(image)
    if not candidates:
        return None

    def rank(image: str) -> tuple[int, int, str]:
        lowered = image.lower()
        base = 0 if "base" in lowered else 1
        return (base, len(image), image)

    return sorted(candidates, key=rank)[0]


def parse_gpu_count_from_container_output(text: str) -> int | None:
    listing = parse_nvidia_smi_listing(text)
    if listing.gpus:
        return len(listing.gpus)
    matches = re.findall(r"^GPU\s+\d+", text, re.M)
    return len(matches) if matches else None
