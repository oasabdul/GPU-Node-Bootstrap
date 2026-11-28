"""Software stack discovery: driver, CUDA report, toolkit, Docker, DCGM."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from gpu_node_bootstrap.discovery.gpu import GpuProbeResult
from gpu_node_bootstrap.discovery.parsing import (
    DockerInfoSnapshot,
    ParseError,
    parse_docker_info_json,
    parse_docker_info_text,
    parse_docker_version_json,
    parse_docker_version_text,
    parse_nvidia_smi_version,
    parse_pgrep_output,
    parse_version_from_text,
    port_is_listening,
)
from gpu_node_bootstrap.discovery.probes import ProbeLog
from gpu_node_bootstrap.discovery.system import PROBE_ENV
from gpu_node_bootstrap.domain.models import (
    ContainerObservation,
    SoftwareInfo,
    SoftwareItem,
)
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.platform.runner import CommandRunner


@dataclass
class DockerProbeResult:
    docker: SoftwareItem
    runtime: SoftwareItem
    info: DockerInfoSnapshot | None


@dataclass
class DcgmProbeResult:
    dcgm: SoftwareItem
    exporter: SoftwareItem
    service: str
    process: bool | None
    port: bool | None


@dataclass
class SoftwareProbeResult:
    software: SoftwareInfo = field(default_factory=SoftwareInfo)
    docker_info: DockerInfoSnapshot | None = None
    cuda_version: str | None = None
    dcgm_service_state: str = "unknown"
    dcgm_exporter_process: bool | None = None
    dcgm_exporter_port: bool | None = None


def probe_software(
    runner: CommandRunner,
    fs: FileSystem,
    probes: ProbeLog,
    gpu: GpuProbeResult,
    container: ContainerObservation,
    *,
    timeout: float = 10.0,
    docker_config_file: str = "/etc/docker/daemon.json",
    dcgm_exporter_port: int = 9400,
) -> SoftwareProbeResult:
    result = SoftwareProbeResult()
    result.cuda_version = gpu.header.cuda_version
    result.software.driver = _driver_item(fs, gpu)
    result.software.cuda = _cuda_item(gpu.header.cuda_version)
    result.software.nvidia_smi = _nvidia_smi_item(runner, probes, gpu, timeout)
    result.software.container_toolkit = _toolkit_item(runner, probes, timeout)
    docker = _docker_item(runner, probes, fs, docker_config_file, timeout)
    result.software.docker = docker.docker
    result.software.docker_gpu_runtime = docker.runtime
    result.docker_info = docker.info

    dcgm = _dcgm_items(runner, probes, timeout)
    result.software.dcgm = dcgm.dcgm
    result.software.dcgm_exporter = dcgm.exporter
    result.dcgm_service_state = dcgm.service
    result.dcgm_exporter_process = dcgm.process
    result.dcgm_exporter_port = dcgm.port
    if dcgm.port is None:
        result.dcgm_exporter_port = _probe_exporter_port(runner, probes, dcgm_exporter_port, timeout)

    result.software.container_gpu_access = SoftwareItem(
        name="container_gpu_access",
        installed=container.visible if container.requested else None,
        detail=(
            container.detail
            if container.detail
            else (
                "not requested; use 'gpu-bootstrap validate --container' to verify" if not container.requested else None
            )
        ),
    )
    return result


def _driver_item(fs: FileSystem, gpu: GpuProbeResult) -> SoftwareItem:
    proc_exists = fs.exists("/proc/driver/nvidia/version")
    detail_parts = []
    if proc_exists:
        detail_parts.append("loaded NVIDIA kernel module reported by procfs")
    if gpu.header.driver_version:
        detail_parts.append("driver version reported by nvidia-smi")
    return SoftwareItem(
        name="driver",
        installed=gpu.driver_version is not None,
        version=gpu.driver_version,
        path="/proc/driver/nvidia/version" if proc_exists else None,
        detail="; ".join(detail_parts) if detail_parts else None,
    )


def _cuda_item(cuda_version: str | None) -> SoftwareItem:
    return SoftwareItem(
        name="cuda",
        installed=cuda_version is not None,
        version=cuda_version,
        detail=(
            "maximum CUDA version reported by nvidia-smi; not inferred from the driver version"
            if cuda_version
            else "nvidia-smi did not report a CUDA version; no guess is made"
        ),
    )


def _nvidia_smi_item(
    runner: CommandRunner,
    probes: ProbeLog,
    gpu: GpuProbeResult,
    timeout: float,
) -> SoftwareItem:
    path = runner.which("nvidia-smi")
    version = gpu.header.smi_version
    detail = None
    if path:
        version_result = probes.run(
            runner,
            "nvidia-smi.version",
            ["nvidia-smi", "--version"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if version_result.ok:
            parsed = parse_nvidia_smi_version(version_result.stdout)
            version = parsed.get("NVIDIA-SMI version") or parsed.get("NVIDIA-SMI") or version
        elif version is None:
            detail = version_result.failure_summary()
    elif gpu.query_attempted:
        detail = "nvidia-smi was not found on PATH"
    return SoftwareItem(
        name="nvidia_smi",
        installed=path is not None,
        version=version,
        path=path,
        detail=detail,
    )


def _toolkit_item(runner: CommandRunner, probes: ProbeLog, timeout: float) -> SoftwareItem:
    ctk_path = runner.which("nvidia-ctk")
    cli_path = runner.which("nvidia-container-cli")
    version = None
    detail_parts: list[str] = []
    if ctk_path:
        ctk = probes.run(
            runner,
            "nvidia-ctk.version",
            ["nvidia-ctk", "--version"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if ctk.ok:
            version = parse_version_from_text(ctk.stdout, "version")
        else:
            detail_parts.append(f"nvidia-ctk --version failed: {ctk.failure_summary(120)}")
    if cli_path:
        cli = probes.run(
            runner,
            "nvidia-container-cli.info",
            ["nvidia-container-cli", "info"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if cli.ok:
            for line in cli.stdout.splitlines():
                if "version" in line.lower() and version is None:
                    version = parse_version_from_text(line)
            detail_parts.append("nvidia-container-cli info succeeded")
        else:
            detail_parts.append(f"nvidia-container-cli info failed: {cli.failure_summary(120)}")
    return SoftwareItem(
        name="container_toolkit",
        installed=bool(ctk_path or cli_path),
        version=version,
        path=ctk_path or cli_path,
        detail="; ".join(detail_parts) if detail_parts else None,
    )


def _docker_item(
    runner: CommandRunner,
    probes: ProbeLog,
    fs: FileSystem,
    docker_config_file: str,
    timeout: float,
) -> DockerProbeResult:
    path = runner.which("docker")
    version = None
    daemon_detail = None
    info: DockerInfoSnapshot | None = None
    if path:
        version_result = probes.run(
            runner,
            "docker.version.json",
            ["docker", "version", "--format", "{{json .}}"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if version_result.ok:
            try:
                version = parse_docker_version_json(version_result.stdout)
            except ParseError:
                version = None
        if version is None:
            fallback = probes.run(
                runner,
                "docker.version",
                ["docker", "version"],
                timeout=timeout,
                env=PROBE_ENV,
                missing_status="unknown",
            )
            if fallback.ok:
                version = parse_docker_version_text(fallback.stdout)

        info_result = probes.run(
            runner,
            "docker.info.json",
            ["docker", "info", "--format", "{{json .}}"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if info_result.ok:
            try:
                info = parse_docker_info_json(info_result.stdout)
            except ParseError as exc:
                probes.parse_failure("docker.info.json", str(exc))
        if info is None:
            info_result = probes.run(
                runner,
                "docker.info",
                ["docker", "info"],
                timeout=timeout,
                env=PROBE_ENV,
                missing_status="unknown",
            )
            if info_result.ok:
                info = parse_docker_info_text(info_result.stdout)
            else:
                daemon_detail = info_result.failure_summary()
    elif not path:
        daemon_detail = "docker was not found on PATH"

    runtimes: dict[str, str | None] = dict(info.runtimes) if info else {}
    default_runtime = info.default_runtime if info else None
    config_detail = None
    if fs.exists(docker_config_file):
        content = fs.read_text(docker_config_file)
        if content is None:
            config_detail = f"cannot read {docker_config_file}"
        else:
            try:
                data = json.loads(content)
                if isinstance(data, dict) and isinstance(data.get("runtimes"), dict):
                    for name, value in data["runtimes"].items():
                        runtimes.setdefault(str(name), value.get("path") if isinstance(value, dict) else None)
                if isinstance(data, dict) and isinstance(data.get("default-runtime"), str):
                    default_runtime = default_runtime or data["default-runtime"]
            except json.JSONDecodeError as exc:
                config_detail = f"invalid JSON in {docker_config_file}: {exc.msg}"

    has_nvidia_runtime = "nvidia" in runtimes
    detail_parts = []
    if info is not None:
        detail_parts.append(f"daemon reachable; runtimes: {', '.join(sorted(runtimes)) or 'none'}")
    elif daemon_detail:
        detail_parts.append(f"daemon unavailable: {daemon_detail}")
    if config_detail:
        detail_parts.append(config_detail)
    if has_nvidia_runtime and info is None:
        detail_parts.append("nvidia runtime present in daemon.json but daemon not verified")

    return DockerProbeResult(
        docker=SoftwareItem(
            name="docker",
            installed=path is not None,
            version=version,
            path=path,
            detail="; ".join(detail_parts) if detail_parts else daemon_detail,
        ),
        runtime=SoftwareItem(
            name="docker_gpu_runtime",
            installed=has_nvidia_runtime if (info is not None or fs.exists(docker_config_file)) else None,
            version=None,
            path=docker_config_file,
            detail=(
                f"nvidia runtime registered; default runtime: {default_runtime or 'unknown'}"
                if has_nvidia_runtime
                else "nvidia runtime is not registered"
                if info is not None
                else None
            ),
        ),
        info=info,
    )


def _dcgm_items(runner: CommandRunner, probes: ProbeLog, timeout: float) -> DcgmProbeResult:
    path = runner.which("dcgmi")
    version = None
    discovery_count = None
    detail_parts: list[str] = []
    if path:
        version_result = probes.run(
            runner,
            "dcgmi.version",
            ["dcgmi", "--version"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if version_result.ok:
            version = parse_version_from_text(version_result.stdout, "version")
        discovery_result = probes.run(
            runner,
            "dcgmi.discovery",
            ["dcgmi", "discovery", "-l"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if discovery_result.ok:
            from gpu_node_bootstrap.discovery.parsing import parse_dcgmi_discovery

            discovery_count = parse_dcgmi_discovery(discovery_result.stdout)
            if discovery_count is not None:
                detail_parts.append(f"{discovery_count} GPU(s) discovered by DCGM")
        else:
            detail_parts.append(f"dcgmi discovery failed: {discovery_result.failure_summary(120)}")

    service_result = probes.run(
        runner,
        "systemctl.nvidia-dcgm",
        ["systemctl", "is-active", "nvidia-dcgm"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    from gpu_node_bootstrap.discovery.parsing import parse_systemctl_active

    service_state = parse_systemctl_active(service_result.stdout) if service_result.ok else "unknown"
    if service_state != "unknown":
        detail_parts.append(f"nvidia-dcgm service {service_state}")

    exporter_path = runner.which("dcgm-exporter")
    exporter_version = None
    exporter_detail_parts: list[str] = []
    if exporter_path:
        exporter_version_result = probes.run(
            runner,
            "dcgm-exporter.version",
            ["dcgm-exporter", "--version"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
        if exporter_version_result.ok:
            exporter_version = parse_version_from_text(exporter_version_result.stdout, "version")
        else:
            exporter_detail_parts.append(
                f"dcgm-exporter --version failed: {exporter_version_result.failure_summary(100)}"
            )

    process = _probe_exporter_process(runner, probes, timeout)
    if process is True:
        exporter_detail_parts.append("dcgm-exporter process running")
    elif process is False:
        exporter_detail_parts.append("no dcgm-exporter process found")
    else:
        exporter_detail_parts.append("process state unknown (pgrep unavailable)")

    return DcgmProbeResult(
        dcgm=SoftwareItem(
            name="dcgm",
            installed=bool(path or version or discovery_count is not None),
            version=version,
            path=path,
            detail="; ".join(detail_parts) if detail_parts else None,
        ),
        exporter=SoftwareItem(
            name="dcgm_exporter",
            installed=bool(exporter_path or process),
            version=exporter_version,
            path=exporter_path,
            detail="; ".join(exporter_detail_parts) if exporter_detail_parts else None,
        ),
        service=service_state,
        process=process,
        port=None,
    )


def _probe_exporter_process(runner: CommandRunner, probes: ProbeLog, timeout: float) -> bool | None:
    result = probes.run(
        runner,
        "pgrep.dcgm-exporter",
        ["pgrep", "-af", "dcgm-exporter"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if result.returncode not in (0, 1):
        result = probes.run(
            runner,
            "pgrep.dcgm-exporter.flags",
            ["pgrep", "-fl", "dcgm-exporter"],
            timeout=timeout,
            env=PROBE_ENV,
            missing_status="unknown",
        )
    if result.error and "command not found" in result.error:
        return None
    return bool(parse_pgrep_output(result.stdout)) if result.ok or result.returncode == 1 else None


def _probe_exporter_port(runner: CommandRunner, probes: ProbeLog, port: int, timeout: float) -> bool | None:
    ss = probes.run(
        runner,
        "ss.dcgm-exporter",
        ["ss", "-ltn"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if ss.ok:
        return port_is_listening(ss.stdout, port)
    lsof = probes.run(
        runner,
        "lsof.dcgm-exporter",
        ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"],
        timeout=timeout,
        env=PROBE_ENV,
        missing_status="unknown",
    )
    if lsof.ok:
        return bool(lsof.stdout.strip())
    if lsof.error and "command not found" in lsof.error:
        return None
    return False if lsof.returncode == 1 else None


def combine_software_container(software: SoftwareInfo, container: ContainerObservation) -> SoftwareInfo:
    software.container_gpu_access = SoftwareItem(
        name="container_gpu_access",
        installed=container.visible if container.requested else None,
        detail=container.detail,
    )
    return software
