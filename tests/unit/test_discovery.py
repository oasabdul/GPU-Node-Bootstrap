"""Discovery integration with fixture-backed command runners."""

from __future__ import annotations

from gpu_node_bootstrap.config import GpuBootstrapConfig
from gpu_node_bootstrap.discovery import collect_discovery
from gpu_node_bootstrap.discovery.container import probe_container_gpu_access
from gpu_node_bootstrap.discovery.gpu import GPU_QUERY_FIELDS
from gpu_node_bootstrap.discovery.probes import ProbeLog
from gpu_node_bootstrap.validation.engine import build_readiness_report
from tests.support import (
    FIXED_NOW,
    build_full_host,
    build_macos_host,
    build_no_gpu_host,
    command,
    result,
)


def test_full_ubuntu_host_discovery():
    runner, fs = build_full_host()
    data = collect_discovery(runner, fs, GpuBootstrapConfig(), now=FIXED_NOW, hostname="gpu-01")
    assert data.system.distro == "ubuntu"
    assert data.system.version == "24.04"
    assert data.system.supported_os is True
    assert data.system.cpu_count == 128
    assert len(data.gpus) == 4
    assert data.gpus[0].architecture == "Hopper"
    assert data.gpus[0].topology["GPU1"] == "NV18"
    assert data.software.driver.version == "570.124.06"
    assert data.software.cuda.version == "12.8"
    assert data.software.docker_gpu_runtime.installed is True
    assert data.software.dcgm_exporter.installed is True
    assert data.cuda_version == "12.8"
    assert data.dcgm_service_state == "active"
    assert data.dcgm_exporter_port is True
    assert data.nouveau_loaded is False
    assert len(data.nvidia_pci_devices) == 5
    assert data.device_access is True
    assert data.raw_outputs["nvidia-smi.query"].startswith("NVIDIA H100")
    assert not [probe for probe in data.probes if probe.status == "error"]


def test_discovery_on_host_without_nvidia_is_graceful():
    runner, fs = build_no_gpu_host()
    data = collect_discovery(runner, fs, GpuBootstrapConfig(), now=FIXED_NOW, hostname="cpu-only")
    assert data.gpus == []
    assert data.software.nvidia_smi.installed is False
    assert data.software.driver.installed is False
    assert any(probe.id == "nvidia-smi.query" for probe in data.probes)
    report = build_readiness_report(
        data,
        GpuBootstrapConfig(),
        node_id="cpu-only",
        node_id_source="hostname",
    )
    assert report.overall_status == "not_ready"
    assert report.summary.required_failures >= 3


def test_discovery_on_macos_falls_back_without_tracebacks():
    runner, fs = build_macos_host()
    data = collect_discovery(runner, fs, GpuBootstrapConfig(), now=FIXED_NOW, hostname="mac")
    assert data.system.os == "darwin"
    assert data.system.architecture == "aarch64"
    assert data.system.distro == "unknown"
    assert data.system.supported_os is False
    assert data.system.kernel == "24.5.0"
    assert data.gpus == []
    assert any(disk.mount == "/" for disk in data.system.disks)
    report = build_readiness_report(data, GpuBootstrapConfig(), node_id="mac", node_id_source="hostname")
    assert report.overall_status == "not_ready"
    unsupported = next(check for check in report.checks if check.id == "os.supported")
    assert unsupported.status == "error"


def test_malformed_nvidia_csv_is_an_error_not_a_traceback():
    runner, fs = build_full_host()
    key = (
        "nvidia-smi",
        f"--query-gpu={GPU_QUERY_FIELDS}",
        "--format=csv,noheader,nounits",
    )
    runner.responses[key] = command("NVIDIA H100, GPU-1, 0000:07:00.0\n")
    data = collect_discovery(runner, fs, GpuBootstrapConfig(), now=FIXED_NOW, hostname="gpu-01")
    assert data.gpus == []
    query_probe = next(probe for probe in data.probes if probe.id == "nvidia-smi.query")
    assert query_probe.status == "error"
    assert "parse failed" in query_probe.message


def test_docker_permission_denied_is_reported_not_raised():
    runner, fs = build_full_host()
    runner.responses[("docker", "info", "--format", "{{json .}}")] = result(
        "",
        returncode=1,
        stderr="permission denied while trying to connect to the Docker daemon socket",
    )
    runner.responses[
        (
            "docker",
            "info",
        )
    ] = result(
        "",
        returncode=1,
        stderr="permission denied while trying to connect to the Docker daemon socket",
    )
    data = collect_discovery(runner, fs, GpuBootstrapConfig(), now=FIXED_NOW, hostname="gpu-01")
    report = build_readiness_report(data, GpuBootstrapConfig(), node_id="gpu-01", node_id_source="config")
    daemon = next(check for check in report.checks if check.id == "docker.daemon")
    assert daemon.status == "error"
    assert "permission denied" in daemon.message


def test_container_probe_selects_local_image_without_pull():
    runner, _fs = build_full_host()
    probes = ProbeLog()
    observation = probe_container_gpu_access(runner, probes)
    assert observation.visible is True
    assert observation.gpu_count == 4
    assert observation.image == "nvidia/cuda:12.4.1-base-ubuntu22.04"
    assert not any(call[:2] == ("docker", "pull") for call in runner.calls)
    run_call = next(call for call in runner.calls if call[:2] == ("docker", "run"))
    assert "--pull=never" in run_call
    assert "--gpus" in run_call


def test_container_probe_refuses_missing_explicit_image():
    runner, _fs = build_full_host()
    runner.responses.pop(
        (
            "docker",
            "image",
            "inspect",
            "--format",
            "{{.Id}}",
            "example/missing:latest",
        ),
        None,
    )
    probes = ProbeLog()
    observation = probe_container_gpu_access(runner, probes, image="example/missing:latest")
    assert observation.attempted is False
    assert observation.visible is None
    assert "not present locally" in (observation.detail or "")
    assert not any(call[:2] == ("docker", "pull") for call in runner.calls)


def test_container_probe_failure_reports_unverified():
    runner, _fs = build_full_host()
    runner.responses[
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
        )
    ] = result(
        "",
        returncode=125,
        stderr='could not select device driver "" with capabilities: [[gpu]]',
    )
    observation = probe_container_gpu_access(runner, ProbeLog())
    assert observation.visible is False
    assert "GPU access failed" in (observation.detail or "")


def test_validation_reports_raw_output_only_when_verbose():
    runner, fs = build_full_host()
    data = collect_discovery(runner, fs, GpuBootstrapConfig(), now=FIXED_NOW, hostname="gpu-01")
    quiet = build_readiness_report(data, GpuBootstrapConfig(), node_id="gpu-01", node_id_source="config")
    verbose = build_readiness_report(
        data,
        GpuBootstrapConfig(),
        node_id="gpu-01",
        node_id_source="config",
        verbose=True,
    )
    quiet_check = next(check for check in quiet.checks if check.id == "gpu.devices_present")
    verbose_check = next(check for check in verbose.checks if check.id == "gpu.devices_present")
    assert "raw_output" not in quiet_check.evidence
    assert verbose_check.evidence["raw_output"]["nvidia-smi.query"].startswith("NVIDIA H100")


def test_docker_daemon_not_running_is_error():
    runner, fs = build_full_host()
    failure = result(
        "",
        returncode=1,
        stderr="Cannot connect to the Docker daemon at unix:///var/run/docker.sock.",
    )
    runner.responses[("docker", "info", "--format", "{{json .}}")] = failure
    runner.responses[
        (
            "docker",
            "info",
        )
    ] = failure
    data = collect_discovery(runner, fs, GpuBootstrapConfig(), now=FIXED_NOW, hostname="gpu-01")
    report = build_readiness_report(data, GpuBootstrapConfig(), node_id="gpu-01", node_id_source="config")
    daemon = next(check for check in report.checks if check.id == "docker.daemon")
    assert daemon.status == "error"
    assert "Cannot connect" in daemon.message
    assert report.overall_status == "not_ready"
