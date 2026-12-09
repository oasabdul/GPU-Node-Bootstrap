"""CLI behavior through typer.testing.CliRunner."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import gpu_node_bootstrap.cli.main as cli_main
from gpu_node_bootstrap.config import default_config
from gpu_node_bootstrap.discovery import collect_discovery
from gpu_node_bootstrap.errors import ConfigurationError
from gpu_node_bootstrap.validation.checks import CHECKS
from tests.support import (
    FIXED_NOW,
    build_full_host,
    build_macos_host,
    build_no_gpu_host,
    make_runtime,
)

runner = CliRunner()


def _patch_runtime(monkeypatch, fake_runner, fs, *, is_root=False):
    runtime = make_runtime(fake_runner, fs, is_root=is_root)
    monkeypatch.setattr(cli_main, "create_runtime", lambda options: runtime)
    return runtime


def _run(*args: str):
    return runner.invoke(cli_main.app, list(args))


def test_cli_version():
    result = _run("version")
    assert result.exit_code == 0
    assert result.stdout.strip() == "gpu-bootstrap 0.1.0"


def test_cli_help_and_usage_exit_code():
    result = _run("--help")
    assert result.exit_code == 0
    assert "gpu-bootstrap" in result.stdout
    bad = _run("not-a-command")
    assert bad.exit_code == 3
    assert "No such command" in bad.stderr


def test_cli_detect_json_without_gpu(monkeypatch):
    fake_runner, fs = build_no_gpu_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    result = _run("detect", "--json")
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == "1.0"
    assert payload["host"] == "gpu-01"
    assert payload["gpus"] == []
    assert payload["generated_at"] == "2026-11-28T00:00:00Z"
    assert payload["system"]["distro"] == "ubuntu"
    assert fake_runner.which("nvidia-smi") is None


def test_cli_detect_output_file(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    result = _run("detect", "--json", "--output", "/tmp/detect.json")
    assert result.exit_code == 0
    assert "/tmp/detect.json" in fs.files
    assert json.loads(result.stdout)["gpus"][0]["name"].startswith("NVIDIA H100")
    assert "/tmp/detect.json" in result.stderr
    assert json.loads(fs.files["/tmp/detect.json"])["gpus"][0]["name"].startswith("NVIDIA H100")


def test_cli_detect_output_write_failure_exits_three(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)

    def fail_write(*args, **kwargs):
        raise OSError("read-only filesystem")

    monkeypatch.setattr(fs, "write_text", fail_write)
    result = _run("detect", "--json", "--output", "/readonly/detect.json")
    assert result.exit_code == 3
    assert "cannot write output file /readonly/detect.json" in result.stderr
    assert "read-only filesystem" in result.stderr
    assert fs.writes == []


def test_cli_inspect_sections(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    gpu = _run("inspect", "--section", "gpu", "--json")
    assert gpu.exit_code == 0
    payload = json.loads(gpu.stdout)
    assert payload["section"] == "gpu"
    assert len(payload["gpus"]) == 4
    os_result = _run("inspect", "--section", "os", "--json")
    assert os_result.exit_code == 0
    assert json.loads(os_result.stdout)["system"]["distro"] == "ubuntu"
    invalid = _run("inspect", "--section", "network")
    assert invalid.exit_code == 3


def test_cli_checks_text_lists_registry_without_probing(monkeypatch):
    def forbidden(options):
        raise AssertionError("checks must not initialize a runtime or probe the host")

    monkeypatch.setattr(cli_main, "create_runtime", forbidden)
    result = _run("checks")
    assert result.exit_code == 0
    assert "GPU BOOTSTRAP CHECK CATALOGUE" in result.stdout
    assert "Static registry only; the host was not probed." in result.stdout
    assert f"{len(CHECKS)} check(s), all categories." in result.stdout
    assert "os.supported" in result.stdout
    assert "gpu.devices_present" in result.stdout
    assert "container.gpu_access" in result.stdout
    assert "required" in result.stdout
    assert "optional" in result.stdout
    assert "fix:" in result.stdout

    filtered = _run("checks", "--category", "docker")
    assert filtered.exit_code == 0
    assert "docker.installed" in filtered.stdout
    assert "docker.nvidia_runtime" in filtered.stdout
    assert "gpu.nvidia_smi" not in filtered.stdout


def test_cli_checks_json_shape_and_category_filter(monkeypatch):
    def forbidden(options):
        raise AssertionError("checks must not initialize a runtime or probe the host")

    monkeypatch.setattr(cli_main, "create_runtime", forbidden)
    result = _run("checks", "--json")
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == "1.0"
    assert payload["category"] is None
    assert payload["total"] == len(payload["checks"]) == len(CHECKS)
    ordering = [(check["category"], check["id"]) for check in payload["checks"]]
    assert ordering == sorted(ordering)
    assert len({check["id"] for check in payload["checks"]}) == len(CHECKS)
    entry = next(check for check in payload["checks"] if check["id"] == "gpu.devices_present")
    assert set(entry) == {
        "id",
        "category",
        "required",
        "severity",
        "condition",
        "description",
        "remediation",
    }
    assert entry["category"] == "gpu"
    assert entry["required"] is True
    assert entry["severity"] == "required"
    assert entry["description"]
    assert entry["remediation"]
    optional = next(check for check in payload["checks"] if check["id"] == "gpu.memory")
    assert optional["required"] is False
    assert optional["severity"] == "optional"

    gpu = _run("checks", "--json", "--category", "GPU")
    assert gpu.exit_code == 0
    filtered = json.loads(gpu.stdout)
    assert filtered["category"] == "gpu"
    assert filtered["total"] == len(filtered["checks"]) > 0
    assert {check["category"] for check in filtered["checks"]} == {"gpu"}
    assert [check["id"] for check in filtered["checks"]] == sorted(
        check["id"] for check in filtered["checks"]
    )
    assert len(filtered["checks"]) < len(payload["checks"])


def test_cli_checks_unknown_category_exits_three(monkeypatch):
    def forbidden(options):
        raise AssertionError("checks must not initialize a runtime or probe the host")

    monkeypatch.setattr(cli_main, "create_runtime", forbidden)
    result = _run("checks", "--category", "not-a-category")
    assert result.exit_code == 3
    assert "unknown --category" in result.stderr
    assert "gpu" in result.stderr


def test_cli_validate_ready_and_not_ready(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    ready = _run("validate", "--json")
    assert ready.exit_code == 0
    payload = json.loads(ready.stdout)
    assert payload["overall_status"] == "ready"
    assert payload["summary"]["required_failures"] == 0

    fake_runner, fs = build_no_gpu_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    failed = _run("validate", "--json")
    assert failed.exit_code == 1
    assert json.loads(failed.stdout)["overall_status"] == "not_ready"


def test_cli_validate_strict_warning(monkeypatch):
    fake_runner, fs = build_full_host()
    runtime = _patch_runtime(monkeypatch, fake_runner, fs)
    original_discover = runtime.discover

    def degraded_discover(**kwargs):
        data = original_discover(**kwargs)
        data.dcgm_exporter_process = False
        data.dcgm_exporter_port = False
        data.software.dcgm_exporter.installed = False
        return data

    runtime.discover = degraded_discover  # type: ignore[method-assign]
    normal = _run("validate", "--json")
    assert normal.exit_code == 2
    assert json.loads(normal.stdout)["overall_status"] == "degraded"
    strict = _run("validate", "--json", "--strict")
    assert strict.exit_code == 1
    assert "Strict:" in strict.stdout or json.loads(strict.stdout)["overall_status"] == "degraded"


def test_cli_validate_container_image_requires_container(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    result = _run("validate", "--container-image", "nvidia/cuda:latest")
    assert result.exit_code == 3
    assert "requires --container" in result.stderr


def test_cli_validate_container_ready(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    result = _run("validate", "--json", "--container")
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    check = next(check for check in payload["checks"] if check["id"] == "container.gpu_access")
    assert check["status"] == "ok"
    assert check["evidence"]["gpu_count"] == 4


def test_cli_validate_verbose_includes_redacted_raw_evidence(monkeypatch):
    fake_runner, fs = build_full_host()
    runtime = _patch_runtime(monkeypatch, fake_runner, fs)
    runtime.verbose = True
    result = _run("--verbose", "validate", "--json")
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    check = next(check for check in payload["checks"] if check["id"] == "gpu.devices_present")
    assert "raw_output" in check["evidence"]


def test_cli_report_demo_and_markdown(monkeypatch):
    called = {"runtime": False}

    def forbidden(options):
        called["runtime"] = True
        raise AssertionError("report --demo must not initialize a live runtime")

    monkeypatch.setattr(cli_main, "create_runtime", forbidden)
    demo = _run("report", "--demo")
    assert demo.exit_code == 0
    assert "GPU NODE READINESS REPORT" in demo.stdout
    assert "Overall     : READY" in demo.stdout
    assert called["runtime"] is False
    as_json = _run("report", "--demo", "--json")
    assert as_json.exit_code == 0
    payload = json.loads(as_json.stdout)
    assert payload["mode"] == "demo"
    assert payload["schema_version"] == "1.0"
    markdown = _run("report", "--demo", "--format", "markdown")
    assert markdown.exit_code == 0
    assert "# GPU Node Readiness Report" in markdown.stdout
    conflict = _run("report", "--demo", "--json", "--format", "markdown")
    assert conflict.exit_code == 3


def test_cli_report_demo_output_file(tmp_path: Path):
    output = tmp_path / "report.json"
    result = _run("report", "--demo", "--json", "--output", str(output))
    assert result.exit_code == 0
    payload = json.loads(output.read_text())
    assert payload["mode"] == "demo"
    assert json.loads(result.stdout)["mode"] == "demo"
    assert "Wrote report to" in result.stderr


def test_cli_doctor_degrades_without_gpu(monkeypatch):
    fake_runner, fs = build_no_gpu_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    result = _run("doctor", "--json")
    assert result.exit_code == 2
    payload = json.loads(result.stdout)
    assert payload["overall_status"] == "degraded"
    assert any(check["id"] == "doctor.nvidia_smi" for check in payload["checks"])


def test_cli_doctor_reports_invalid_config(monkeypatch):
    fake_runner, fs = build_no_gpu_host()
    runtime = make_runtime(fake_runner, fs)

    def broken(options):
        raise ConfigurationError("unknown key: bad_key")

    monkeypatch.setattr(cli_main, "create_runtime", broken)
    monkeypatch.setattr(cli_main, "create_default_runtime", lambda options: runtime)
    result = _run("doctor", "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    config_check = next(check for check in payload["checks"] if check["id"] == "doctor.config")
    assert config_check["status"] == "error"
    assert payload["config_source"] == "invalid"


def test_cli_config_validate_and_schema(tmp_path: Path):
    valid_path = Path(__file__).parent.parent / "fixtures" / "config_valid.yaml"
    result = _run("--config", str(valid_path), "config", "validate", "--json")
    assert result.exit_code == 0
    assert json.loads(result.stdout)["valid"] is True

    invalid_path = Path(__file__).parent.parent / "fixtures" / "config_unknown_key.yaml"
    invalid = _run("--config", str(invalid_path), "config", "validate", "--json")
    assert invalid.exit_code == 3
    assert json.loads(invalid.stdout)["valid"] is False

    schema = _run("config", "schema")
    assert schema.exit_code == 0
    schema_payload = json.loads(schema.stdout)
    assert schema_payload["title"] == "GpuBootstrapConfig"


def test_cli_install_invalid_component_and_dry_run(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    invalid = _run("install", "--component", "cuda")
    assert invalid.exit_code == 3
    assert "unknown --component" in invalid.stderr
    dry_run = _run("install", "--component", "toolkit", "--dry-run")
    assert dry_run.exit_code == 0
    assert "DRY RUN" in dry_run.stdout
    assert "nvidia-container-toolkit" in dry_run.stdout
    assert fs.writes == []


def test_cli_install_unsupported_platform_is_exit_four(monkeypatch):
    fake_runner, fs = build_macos_host()
    runtime = _patch_runtime(monkeypatch, fake_runner, fs)
    data = collect_discovery(fake_runner, fs, default_config(), now=FIXED_NOW, hostname=runtime.hostname)
    assert data.system.supported_os is False
    result = _run("install", "--dry-run")
    assert result.exit_code == 4
    assert "not supported" in result.stderr


def test_cli_configure_runtime_dry_run_is_idempotent(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    result = _run("configure", "--component", "runtime", "--dry-run")
    assert result.exit_code == 0
    assert "Already satisfied" in result.stdout


def test_cli_print_rollback(monkeypatch):
    fake_runner, fs = build_full_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    result = _run("install", "--component", "driver", "--print-rollback")
    assert result.exit_code == 0
    assert "not automated" in result.stdout
    result = _run("configure", "--component", "runtime", "--print-rollback")
    assert result.exit_code == 0
    assert "restore the pre-change Docker configuration" in result.stdout


def test_cli_bad_option_exit_three():
    result = _run("validate", "--not-an-option")
    assert result.exit_code == 3
    assert "No such option" in result.stderr


def test_cli_main_usage_exit_three():
    with pytest.raises(SystemExit) as exc:
        cli_main.main(["not-a-command"])
    assert exc.value.code == 3


def test_cli_report_live_not_ready_still_exits_zero(monkeypatch):
    fake_runner, fs = build_no_gpu_host()
    _patch_runtime(monkeypatch, fake_runner, fs)
    result = _run("report")
    assert result.exit_code == 0
    assert "Overall     : NOT READY" in result.stdout
    as_json = _run("report", "--json")
    assert as_json.exit_code == 0
    assert json.loads(as_json.stdout)["overall_status"] == "not_ready"
