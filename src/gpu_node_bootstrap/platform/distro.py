"""Operating-system and distribution adapters.

Validation depends on the :class:`DistroAdapter` protocol, not on Ubuntu
specifics. Adding another supported distribution means adding an adapter and
registering it; check implementations stay unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

SUPPORTED_UBUNTU_VERSIONS = ("22.04", "24.04")
SUPPORTED_ARCHITECTURES = ("x86_64", "aarch64")

SUPPORTED_OS_MESSAGE = "Ubuntu 22.04 LTS or 24.04 LTS on x86_64 or aarch64"


@dataclass(frozen=True)
class DistroInfo:
    id: str = "unknown"
    name: str = "Unknown"
    version_id: str | None = None
    codename: str | None = None
    arch: str = "unknown"

    @property
    def supported_architecture(self) -> bool:
        return normalize_arch(self.arch) in SUPPORTED_ARCHITECTURES


@dataclass(frozen=True)
class SupportDecision:
    status: Literal["ok", "warning", "error"]
    message: str
    remediation: str | None = None


@dataclass(frozen=True)
class OfficialLinks:
    driver: str = "https://ubuntu.com/server/docs/nvidia-drivers-installation"
    docker: str = "https://docs.docker.com/engine/install/ubuntu/"
    toolkit: str = "https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html"
    dcgm: str = "https://docs.nvidia.com/datacenter/dcgm/latest/installation.html"
    dcgm_exporter: str = "https://docs.nvidia.com/datacenter/dcgm/latest/installation/install-dcgm-exporter.html"
    container_toolkit_repo: str = "https://nvidia.github.io/libnvidia-container/stable/deb/"
    docker_key: str = "https://download.docker.com/linux/ubuntu/gpg"
    docker_repo: str = "https://download.docker.com/linux/ubuntu"


@runtime_checkable
class DistroAdapter(Protocol):
    """Distribution policy used by validation and installation."""

    @property
    def info(self) -> DistroInfo: ...

    @property
    def official_links(self) -> OfficialLinks: ...

    def support(self) -> SupportDecision: ...

    def apt_architecture(self) -> str | None: ...

    @property
    def is_debian_family(self) -> bool: ...


def normalize_arch(arch: str | None) -> str:
    value = (arch or "").strip().lower()
    mapping = {
        "x86_64": "x86_64",
        "amd64": "x86_64",
        "x64": "x86_64",
        "aarch64": "aarch64",
        "arm64": "aarch64",
    }
    return mapping.get(value, value or "unknown")


def parse_os_release(text: str) -> dict[str, str]:
    """Parse ``/etc/os-release`` syntax without executing a shell."""

    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            quote = value[0]
            value = value[1:-1]
            if quote == '"':
                value = value.replace(r"\\", "\\").replace(r"\"", '"').replace(r"\$", "$").replace(r"\`", "`")
        if key:
            values[key] = value
    return values


@dataclass(frozen=True)
class UbuntuAdapter:
    """Ubuntu LTS adapter for 22.04 and 24.04."""

    info: DistroInfo
    official_links: OfficialLinks = field(default_factory=OfficialLinks)

    def support(self) -> SupportDecision:
        version = self.info.version_id or "unknown"
        pretty = self.info.name or "Ubuntu"
        if version in SUPPORTED_UBUNTU_VERSIONS:
            return SupportDecision(
                "ok",
                f"{pretty} {version} LTS is supported",
            )
        return SupportDecision(
            "error",
            f"{pretty} {version} is not a supported target; supported: Ubuntu 22.04/24.04 LTS",
            (
                "Install Ubuntu 22.04 LTS or 24.04 LTS, or add a distro adapter "
                "for this release. See docs/architecture.md."
            ),
        )

    def apt_architecture(self) -> str | None:
        arch = normalize_arch(self.info.arch)
        return {"x86_64": "amd64", "aarch64": "arm64"}.get(arch)

    @property
    def is_debian_family(self) -> bool:
        return True


@dataclass(frozen=True)
class GenericDistroAdapter:
    """Fallback adapter for unsupported operating systems."""

    info: DistroInfo
    official_links: OfficialLinks = field(default_factory=OfficialLinks)

    def support(self) -> SupportDecision:
        if self.info.id == "unknown":
            label = self.info.name or "this operating system"
        else:
            label = f"{self.info.name} {self.info.version_id or ''}".strip()
        return SupportDecision(
            "error",
            f"{label} is not supported; supported: {SUPPORTED_OS_MESSAGE}",
            (
                "Run on Ubuntu 22.04/24.04 LTS. Read-only detection works elsewhere, "
                "but installation and runtime configuration require a supported adapter."
            ),
        )

    def apt_architecture(self) -> str | None:
        return None

    @property
    def is_debian_family(self) -> bool:
        return False


def adapter_for(info: DistroInfo) -> DistroAdapter:
    if info.id == "ubuntu":
        return UbuntuAdapter(info)
    return GenericDistroAdapter(info)


def parse_kernel_version(kernel: str | None) -> tuple[int, int] | None:
    if not kernel:
        return None
    match = re.match(r"^(\d+)\.(\d+)", kernel.strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def ubuntu_codename(version_id: str | None) -> str | None:
    return {"22.04": "jammy", "24.04": "noble"}.get(version_id or "")
