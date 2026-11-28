"""Readiness checks, severity, thresholds, and exit-code behavior."""

from __future__ import annotations

from gpu_node_bootstrap.config import GpuBootstrapConfig, default_config
from gpu_node_bootstrap.discovery import collect_discovery
from gpu_node_bootstrap.domain.readiness import (
    determine_overall_status,
    exit_code_for_status,
    strict_failure_count,
)
from gpu_node_bootstrap.validation.checks import CHECKS, check_catalogue, check_categories
from gpu_node_bootstrap.validation.engine import build_readiness_report
from tests.support import FIXED_NOW, build_full_host, build_no_gpu_host, command, fixture


def _full_report(config: GpuBootstrapConfig | None = None, **discover_kwargs):
    runner, fs = build_full_host()
    data = collect_discovery(
        runner,
        fs,
        config or default_config(),
        now=FIXED_NOW,
        hostname="gpu-01",
        **discover_kwargs,
    )
    report = build_readiness_report(
        data,
        config or default_config(),
        node_id="gpu-01",
        node_id_source="config",
    )
    return data, report, runner, fs


def test_check_catalogue_metadata_is_complete_and_stable():
    entries = check_catalogue()
    assert len(entries) == len(CHECKS) == 30
    assert len({entry.id for entry in entries}) == len(entries)
    assert [entry.category for entry in entries] == sorted(entry.category for entry in entries)
    assert {entry.category for entry in entries} == set(check_categories())
    assert all(entry.description for entry in entries)
    assert all(entry.remediation for entry in entries)
    assert all(entry.severity == ("required" if entry.required else "optional") for entry in entries)
    by_id = {entry.id: entry for entry in entries}
    assert by_id["permissions.device_nodes"].condition == "Linux with visible GPUs"
    assert by_id["container.gpu_access"].condition == "--container requested"
    assert by_id["docker.installed"].required is True
    assert by_id["gpu.memory"].required is False


def test_healthy_host_is_ready():
    _data, report, _, _ = _full_report()
    assert report.overall_status == "ready"
    assert report.summary.ok == 29
    assert report.summary.error == 0
    assert report.summary.warning == 0
    assert report.summary.required_failures == 0
    assert report.summary.unknown == 1  # container access not requested
    assert next(check for check in report.checks if check.id == "container.gpu_access").required is False
    assert len({check.id for check in report.checks}) == len(report.checks)
    assert report.mode == "live"
    assert report.schema_version == "1.0"
    assert all(check.evidence for check in report.checks if check.status == "ok")


def test_no_gpu_host_is_not_ready():
    runner, fs = build_no_gpu_host()
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="cpu-only")
    report = build_readiness_report(data, default_config(), node_id="cpu-only", node_id_source="hostname")
    assert report.overall_status == "not_ready"
    assert report.summary.required_failures > 0
    ids = {check.id: check for check in report.checks}
    assert ids["gpu.nvidia_smi"].status == "error"
    assert ids["gpu.devices_present"].status == "error"
    assert ids["gpu.driver_loaded"].status == "error"
    assert exit_code_for_status(report.overall_status) == 1


def test_unsupported_distro_is_an_error_even_with_gpus():
    _, _, runner, fs = _full_report()
    fs.files["/etc/os-release"] = fixture("os_release_debian_12.txt")
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="gpu-01")
    report = build_readiness_report(data, default_config(), node_id="gpu-01", node_id_source="config")
    os_check = next(check for check in report.checks if check.id == "os.supported")
    assert os_check.status == "error"
    assert report.overall_status == "not_ready"


def test_strict_makes_optional_warning_fail():
    runner, fs = build_full_host()
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="gpu-01")
    data.dcgm_exporter_process = False
    data.dcgm_exporter_port = False
    data.software.dcgm_exporter.installed = False
    report = build_readiness_report(data, default_config(), node_id="gpu-01", node_id_source="config")
    exporter = next(check for check in report.checks if check.id == "dcgm.exporter")
    assert exporter.status == "warning"
    assert report.overall_status == "degraded"
    assert exit_code_for_status(report.overall_status) == 2
    assert exit_code_for_status(report.overall_status, strict=True) == 1
    assert strict_failure_count(report) == 1


def test_disk_threshold_failure():
    config = default_config()
    config.spec.thresholds.min_free_disk_gb = 5000
    _, report, _, _ = _full_report(config)
    check = next(check for check in report.checks if check.id == "storage.disk_space")
    assert check.status == "error"
    assert "below the" in check.message
    assert report.overall_status == "not_ready"


def test_gpu_memory_warning_threshold():
    runner, fs = build_full_host()
    query_key = next(key for key in runner.responses if key and key[0] == "nvidia-smi" and "--query-gpu" in key[1])
    runner.responses[query_key] = command(
        "NVIDIA H100 80GB HBM3, GPU-1, 0000:07:00.0, 81559, 81000, 3, 32, 95, 700, 700, 570.1, 9.0\n"
    )
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="gpu-01")
    report = build_readiness_report(data, default_config(), node_id="gpu-01", node_id_source="config")
    check = next(check for check in report.checks if check.id == "gpu.memory")
    assert check.status == "warning"
    assert report.overall_status == "degraded"


def test_thermal_warning_threshold():
    config = default_config()
    config.spec.thresholds.max_gpu_temperature_c = 30
    _, report, _, _ = _full_report(config)
    check = next(check for check in report.checks if check.id == "gpu.thermal")
    assert check.status == "warning"


def test_conflicting_driver_branches_and_nouveau():
    runner, fs = build_full_host()
    dpkg_key = next(key for key in runner.responses if key and key[0] == "dpkg-query")
    runner.responses[dpkg_key] = command("nvidia-driver-570\t570.1\tii\nnvidia-driver-535\t535.1\tii\n")
    runner.responses[("lsmod",)] = command("nouveau\nnvidia\n")
    fs.files["/sys/module/nouveau"] = ""
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="gpu-01")
    report = build_readiness_report(data, default_config(), node_id="gpu-01", node_id_source="config")
    ids = {check.id: check for check in report.checks}
    assert ids["driver.multiple_packages"].status == "error"
    assert ids["driver.nouveau"].status == "error"
    assert report.overall_status == "not_ready"
    assert "conflicting" in (ids["driver.multiple_packages"].remediation or "").lower() or (
        "Remove" in (ids["driver.multiple_packages"].remediation or "")
    )


def test_driver_present_but_no_gpus_never_claims_ready():
    runner, fs = build_full_host()
    query_key = next(key for key in runner.responses if key and key[0] == "nvidia-smi" and "--query-gpu" in key[1])
    runner.responses[query_key] = command("")
    runner.responses[("nvidia-smi", "-L")] = command("")
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="gpu-01")
    report = build_readiness_report(data, default_config(), node_id="gpu-01", node_id_source="config")
    assert len(data.gpus) == 0
    assert report.overall_status == "not_ready"
    assert next(c for c in report.checks if c.id == "gpu.devices_present").status == "error"


def test_container_check_when_requested_and_visible():
    _, report, _, _ = _full_report(container_requested=True)
    check = next(check for check in report.checks if check.id == "container.gpu_access")
    assert check.status == "ok"
    assert check.required is True
    assert report.overall_status == "ready"
    assert report.summary.unknown == 0


def test_container_check_missing_local_image_is_unverified():
    runner, fs = build_full_host()
    data = collect_discovery(
        runner,
        fs,
        default_config(),
        now=FIXED_NOW,
        hostname="gpu-01",
        container_requested=True,
        container_image="example/missing:latest",
    )
    report = build_readiness_report(data, default_config(), node_id="gpu-01", node_id_source="config")
    check = next(check for check in report.checks if check.id == "container.gpu_access")
    assert check.status == "unknown"
    assert report.overall_status == "unknown"
    assert exit_code_for_status(report.overall_status) == 2
    assert exit_code_for_status(report.overall_status, strict=True) == 1


def test_missing_toolkit_is_not_ready():
    runner, fs = build_full_host()
    runner.programs.discard("nvidia-ctk")
    runner.programs.discard("nvidia-container-cli")
    runner.responses.pop(("nvidia-ctk", "--version"), None)
    runner.responses.pop(("nvidia-container-cli", "info"), None)
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="gpu-01")
    report = build_readiness_report(data, default_config(), node_id="gpu-01", node_id_source="config")
    ids = {check.id: check for check in report.checks}
    assert ids["toolkit.installed"].status == "error"
    assert report.overall_status == "not_ready"


def test_summary_and_overall_logic_edges():
    from gpu_node_bootstrap.domain.models import CheckResult

    def check(status: str, required: bool = True):
        return CheckResult(
            id=f"x.{status}.{required}",
            category="x",
            status=status,  # type: ignore[arg-type]
            message="m",
            required=required,
        )

    assert determine_overall_status([check("ok")]) == "ready"
    assert determine_overall_status([check("warning")]) == "degraded"
    assert determine_overall_status([check("error")]) == "not_ready"
    assert determine_overall_status([check("unknown")]) == "unknown"
    assert determine_overall_status([check("ok"), check("warning", required=False)]) == "degraded"
    assert determine_overall_status([check("ok"), check("error", required=False)]) == "degraded"
    assert determine_overall_status([check("ok"), check("unknown", required=False)]) == "ready"


def test_dkms_failure_is_an_error():
    runner, fs = build_full_host()
    runner.responses[("dkms", "status")] = command("nvidia/570.124.06, 6.8.0-45-generic, x86_64: failed\n")
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="gpu-01")
    report = build_readiness_report(data, default_config(), node_id="gpu-01", node_id_source="config")
    check = next(c for c in report.checks if c.id == "driver.dkms")
    assert check.status == "error"
