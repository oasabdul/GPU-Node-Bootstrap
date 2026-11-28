"""Test doubles and fixture host builders."""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from gpu_node_bootstrap.cli.runtime import Runtime
from gpu_node_bootstrap.config import GpuBootstrapConfig, LoadedConfig
from gpu_node_bootstrap.discovery.gpu import GPU_QUERY_FIELDS
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.platform.runner import CommandResult, CommandRunner

FIXTURES = Path(__file__).parent / "fixtures"
FIXED_NOW = datetime(2026, 11, 28, 0, 0, 0, tzinfo=UTC)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@dataclass
class FakeRunner:
    responses: dict[tuple[str, ...], CommandResult]
    programs: set[str] = field(default_factory=set)
    calls: list[tuple[str, ...]] = field(default_factory=list)
    envs: list[Mapping[str, str] | None] = field(default_factory=list)
    on_run: Callable[[tuple[str, ...], CommandResult], None] | None = None

    def run(
        self,
        argv: Sequence[str],
        *,
        timeout: float = 10.0,
        env: Mapping[str, str] | None = None,
        cwd: str | None = None,
    ) -> CommandResult:
        key = tuple(str(part) for part in argv)
        self.calls.append(key)
        self.envs.append(env)
        result = self.responses.get(key)
        if result is None:
            result = CommandResult(
                argv=key,
                returncode=127,
                error=f"command not found: {key[0]}",
            )
        if self.on_run is not None:
            self.on_run(key, result)
        return result

    def which(self, program: str) -> str | None:
        return f"/usr/bin/{program}" if program in self.programs else None

    def called(self, *argv: str) -> bool:
        return tuple(argv) in self.calls

    def calls_with_program(self, program: str) -> list[tuple[str, ...]]:
        return [call for call in self.calls if call and call[0] == program]

    def mutation_calls(self) -> list[tuple[str, ...]]:
        """Commands that would change state in installation tests."""

        mutators = {
            "apt-get",
            "apt",
            "curl",
            "gpg",
            "systemctl",
            "nvidia-ctk",
            "ubuntu-drivers",
            "chmod",
            "install",
            "rm",
        }
        return [call for call in self.calls if call and call[0] in mutators]


class FakeFileSystem:
    def __init__(
        self,
        files: Mapping[str, str] | None = None,
        directories: set[str] | None = None,
        access: Mapping[str, bool] | None = None,
    ) -> None:
        self.files: dict[str, str] = dict(files or {})
        self.directories: set[str] = set(directories or ())
        self.access_map = dict(access or {})
        self.writes: list[tuple[str, str]] = []
        self.appends: list[tuple[str, str]] = []
        self.copies: list[tuple[str, str]] = []
        for path in self.files:
            self._add_parents(path)

    def _add_parents(self, path: str) -> None:
        parent = str(Path(path).parent)
        while parent and parent != "/":
            self.directories.add(parent)
            parent = str(Path(parent).parent)
        self.directories.add("/")

    def read_text(self, path: str | os.PathLike[str]) -> str | None:
        return self.files.get(str(path))

    def exists(self, path: str | os.PathLike[str]) -> bool:
        value = str(path)
        return value in self.files or value in self.directories

    def is_file(self, path: str | os.PathLike[str]) -> bool:
        return str(path) in self.files

    def is_dir(self, path: str | os.PathLike[str]) -> bool:
        return str(path) in self.directories

    def glob(self, pattern: str) -> list[str]:
        return sorted(path for path in self.files if fnmatch.fnmatch(path, pattern))

    def access(self, path: str | os.PathLike[str], mode: int = os.R_OK) -> bool:
        value = str(path)
        if not self.exists(value):
            return False
        return self.access_map.get(value, True)

    def listdir(self, path: str | os.PathLike[str]) -> list[str]:
        directory = str(path)
        if directory not in self.directories:
            return []
        names = set()
        for candidate in (*self.files, *self.directories):
            if str(Path(candidate).parent) == directory:
                names.add(Path(candidate).name)
        return sorted(names)

    def write_text(
        self,
        path: str | os.PathLike[str],
        content: str,
        *,
        mode: int = 0o644,
        create_parents: bool = True,
    ) -> None:
        value = str(path)
        if create_parents:
            self._add_parents(value)
        self.files[value] = content
        self.writes.append((value, content))

    def append_text(
        self,
        path: str | os.PathLike[str],
        content: str,
        *,
        mode: int = 0o644,
        create_parents: bool = True,
    ) -> None:
        value = str(path)
        if create_parents:
            self._add_parents(value)
        self.files[value] = self.files.get(value, "") + content
        self.appends.append((value, content))

    def copy_file(
        self,
        source: str | os.PathLike[str],
        destination: str | os.PathLike[str],
        *,
        create_parents: bool = True,
    ) -> bool:
        src, dst = str(source), str(destination)
        if src not in self.files:
            return False
        if create_parents:
            self._add_parents(dst)
        self.files[dst] = self.files[src]
        self.copies.append((src, dst))
        return True

    def mkdir(self, path: str | os.PathLike[str]) -> None:
        value = str(path)
        self.directories.add(value)
        self._add_parents(value)

    def unlink(self, path: str | os.PathLike[str]) -> bool:
        return self.files.pop(str(path), None) is not None


def result(
    stdout: str = "",
    *,
    returncode: int = 0,
    stderr: str = "",
    error: str | None = None,
    argv: Sequence[str] = (),
) -> CommandResult:
    return CommandResult(
        argv=tuple(argv),
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        error=error,
    )


def command(stdout: str = "", **kwargs: object) -> CommandResult:
    return result(stdout, **kwargs)  # type: ignore[arg-type]


def build_full_host() -> tuple[FakeRunner, FakeFileSystem]:
    responses: dict[tuple[str, ...], CommandResult] = {
        ("uname", "-s"): command("Linux\n"),
        ("uname", "-r"): command("6.8.0-45-generic\n"),
        ("uname", "-m"): command("x86_64\n"),
        ("lscpu",): command(fixture("lscpu.txt")),
        ("df", "-B1"): command(fixture("df_B1.txt")),
        ("ip", "-j", "addr", "show"): command(fixture("ip_addr.json")),
        (
            "nvidia-smi",
            f"--query-gpu={GPU_QUERY_FIELDS}",
            "--format=csv,noheader,nounits",
        ): command(fixture("nvidia_smi_query.csv")),
        ("nvidia-smi",): command(fixture("nvidia_smi_full.txt")),
        ("nvidia-smi", "-L"): command(fixture("nvidia_smi_L.txt")),
        ("nvidia-smi", "topo", "-m"): command(fixture("nvidia_smi_topo.txt")),
        ("nvidia-smi", "--version"): command(
            "NVIDIA-SMI version  : 570.124.06\n"
            "NVML version        : 570.124.06\n"
            "DRIVER version      : 570.124.06\n"
            "CUDA Version        : 12.8\n"
        ),
        ("lspci", "-D"): command(fixture("lspci_D.txt")),
        ("nvidia-ctk", "--version"): command(fixture("nvidia_ctk_version.txt")),
        ("nvidia-container-cli", "info"): command(fixture("nvidia_container_cli_info.txt")),
        ("docker", "version", "--format", "{{json .}}"): command(
            '{"Client":{"Version":"27.5.1"},"Server":{"Version":"27.5.1"}}'
        ),
        ("docker", "info", "--format", "{{json .}}"): command(fixture("docker_info.json")),
        ("docker", "info"): command(fixture("docker_info.txt")),
        ("docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"): command(fixture("docker_images.txt")),
        (
            "docker",
            "image",
            "inspect",
            "--format",
            "{{.Id}}",
            "nvidia/cuda:12.4.1-base-ubuntu22.04",
        ): command("sha256:abcdef\n"),
        (
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--gpus",
            "all",
            "nvidia/cuda:12.4.1-base-ubuntu22.04",
            "nvidia-smi",
            "-L",
        ): command(fixture("container_nvidia_smi_L.txt")),
        ("dcgmi", "--version"): command(fixture("dcgmi_version.txt")),
        ("dcgmi", "discovery", "-l"): command(fixture("dcgmi_discovery.txt")),
        ("systemctl", "is-active", "nvidia-dcgm"): command("active\n"),
        ("systemctl", "is-enabled", "nvidia-dcgm"): command("enabled\n"),
        ("systemctl", "is-active", "nvidia-dcgm-exporter"): command("active\n"),
        ("systemctl", "is-enabled", "nvidia-dcgm-exporter"): command("enabled\n"),
        ("systemctl", "is-active", "docker"): command("active\n"),
        ("systemctl", "is-enabled", "docker"): command("enabled\n"),
        ("dcgm-exporter", "--version"): command(fixture("dcgm_exporter_version.txt")),
        ("pgrep", "-af", "dcgm-exporter"): command("12345 /usr/bin/dcgm-exporter\n"),
        ("ss", "-ltn"): command(fixture("ss_ports.txt")),
        (
            "dpkg-query",
            "-W",
            "-f=${Package}\t${Version}\t${db:Status-Abbrev}\n",
            "nvidia-driver-*",
            "cuda-drivers*",
            "nvidia-dkms-*",
        ): command(fixture("dpkg_nvidia.txt")),
        ("lsmod",): command(fixture("lsmod.txt")),
        ("dkms", "status"): command(fixture("dkms_status.txt")),
        ("ubuntu-drivers", "devices"): command(fixture("ubuntu_drivers_devices.txt")),
        ("apt-cache", "policy", "datacenter-gpu-manager-4-cuda12"): command(fixture("apt_cache_policy_available.txt")),
        ("apt-cache", "policy", "datacenter-gpu-manager-exporter"): command(
            fixture("apt_cache_policy_available.txt").replace(
                "datacenter-gpu-manager-4-cuda12", "datacenter-gpu-manager-exporter"
            )
        ),
    }
    programs = {
        "nvidia-smi",
        "lspci",
        "nvidia-ctk",
        "nvidia-container-cli",
        "docker",
        "dcgmi",
        "dcgm-exporter",
        "ubuntu-drivers",
        "gpg",
        "curl",
    }
    files = {
        "/etc/os-release": fixture("os_release_ubuntu_24.04.txt"),
        "/proc/meminfo": fixture("proc_meminfo.txt"),
        "/proc/driver/nvidia/version": fixture("proc_driver_nvidia_version.txt"),
        "/proc/driver/nvidia/gpus/00000000:07:00.0/information": fixture("proc_driver_nvidia_information.txt"),
        "/etc/docker/daemon.json": fixture("docker_daemon_with_nvidia.json"),
        **{f"/dev/nvidia{index}": "" for index in range(4)},
        "/dev/nvidiactl": "",
        "/dev/nvidia-uvm": "",
        "/dev/nvidia-uvm-tools": "",
    }
    fs = FakeFileSystem(
        files=files,
        directories={
            "/dev",
            "/sys",
            "/var",
            "/var/log",
            "/etc",
            "/etc/apt",
            "/etc/apt/keyrings",
            "/etc/apt/sources.list.d",
            "/usr",
            "/usr/share",
            "/usr/share/keyrings",
        },
    )
    return FakeRunner(responses=responses, programs=programs), fs


def build_no_gpu_host() -> tuple[FakeRunner, FakeFileSystem]:
    responses = {
        ("uname", "-s"): command("Linux\n"),
        ("uname", "-r"): command("6.8.0-45-generic\n"),
        ("uname", "-m"): command("x86_64\n"),
        ("lscpu",): command(fixture("lscpu.txt")),
        ("df", "-B1"): command(fixture("df_B1.txt")),
        ("ip", "-j", "addr", "show"): command(fixture("ip_addr.json")),
    }
    fs = FakeFileSystem(
        files={"/etc/os-release": fixture("os_release_ubuntu_24.04.txt")},
        directories={"/etc", "/var", "/var/log"},
    )
    return FakeRunner(responses=responses, programs=set()), fs


def build_macos_host() -> tuple[FakeRunner, FakeFileSystem]:
    responses = {
        ("uname", "-s"): command("Darwin\n"),
        ("uname", "-r"): command("24.5.0\n"),
        ("uname", "-m"): command("arm64\n"),
        ("sysctl", "-n", "machdep.cpu.brand_string"): command("Apple M1 Pro\n"),
        ("sysctl", "-n", "hw.memsize"): command("34359738368\n"),
        ("df", "-B1"): result("", returncode=64, stderr="df: invalid option -- B"),
        ("df", "-k"): command(fixture("df_k_macos.txt")),
        ("ip", "-j", "addr", "show"): result("", returncode=127, error="command not found: ip"),
        ("ifconfig", "-a"): command(fixture("ifconfig_macos.txt")),
        ("nvidia-smi",): result("", returncode=127, error="command not found: nvidia-smi"),
    }
    fs = FakeFileSystem(files={}, directories={"/var", "/var/log"})
    return FakeRunner(responses=responses, programs=set()), fs


def make_runtime(
    runner: CommandRunner,
    fs: FileSystem,
    *,
    config: GpuBootstrapConfig | None = None,
    is_root: bool = False,
    verbose: bool = False,
    hostname: str = "gpu-01",
) -> Runtime:
    return Runtime(
        runner=runner,
        fs=fs,
        loaded=LoadedConfig(
            config=config or GpuBootstrapConfig(),
            path=None,
            source="default",
            env_overrides=[],
        ),
        hostname=hostname,
        is_root=is_root,
        verbose=verbose,
        debug=False,
        clock=lambda: FIXED_NOW,
    )


def docker_packages_installed() -> set[str]:
    return {
        "docker-ce",
        "docker-ce-cli",
        "containerd.io",
        "docker-buildx-plugin",
        "docker-compose-plugin",
        "ca-certificates",
        "curl",
    }


def toolkit_packages_installed() -> set[str]:
    return {
        "nvidia-container-toolkit",
        "nvidia-container-toolkit-base",
        "libnvidia-container-tools",
        "libnvidia-container1",
        "ca-certificates",
        "curl",
        "gnupg2",
    }
