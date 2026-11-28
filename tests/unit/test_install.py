"""Installation/configuration safety, idempotency, backups, and logging."""

from __future__ import annotations

import json

import pytest

from gpu_node_bootstrap.config import default_config
from gpu_node_bootstrap.discovery import collect_discovery
from gpu_node_bootstrap.errors import (
    ComponentUnsupportedError,
    InstallationError,
    SafetyError,
    UnsupportedEnvironmentError,
)
from gpu_node_bootstrap.installation import (
    InstallationService,
    NoopPackageManager,
    render_change_outcome,
)
from tests.support import (
    FIXED_NOW,
    FakeFileSystem,
    build_full_host,
    command,
    docker_packages_installed,
    fixture,
    make_runtime,
    result,
    toolkit_packages_installed,
)


def _service(
    *,
    installed: set[str] | None = None,
    candidates: dict[str, str] | None = None,
    is_root: bool = True,
    config=None,
    runner=None,
    fs=None,
):
    if runner is None or fs is None:
        default_runner, default_fs = build_full_host()
        runner = runner or default_runner
        fs = fs or default_fs
    runtime = make_runtime(runner, fs, config=config or default_config(), is_root=is_root)
    data = collect_discovery(runner, fs, runtime.config, now=FIXED_NOW, hostname="gpu-01")
    pm = NoopPackageManager(
        installed=installed or set(),
        candidates=candidates
        if candidates is not None
        else {
            "datacenter-gpu-manager-4-cuda12": "1:4.1.1-1",
            "datacenter-gpu-manager-exporter": "1:4.1.1-1",
        },
    )
    service = InstallationService(
        runner,
        fs,
        runtime.config,
        runtime.adapter(data),
        data,
        package_manager=pm,
        is_root=is_root,
        clock=lambda: FIXED_NOW,
    )
    return service, runner, fs, data, pm


def test_dry_run_docker_prints_commands_and_changes_nothing():
    service, runner, fs, _, _ = _service()
    runner.responses[("systemctl", "is-active", "docker")] = result("inactive\n", returncode=3)
    outcome = service.change("install", "docker", dry_run=True, yes=False, log_file="/tmp/install.log")
    rendered = render_change_outcome(outcome)
    assert "DRY RUN" in rendered
    assert "install -d -m 0755 /etc/apt/keyrings" in rendered
    assert "curl -fsSL https://download.docker.com/linux/ubuntu/gpg" in rendered
    assert "apt-get install --yes --no-install-recommends docker-ce" in rendered
    assert "systemctl enable --now docker" in rendered
    assert fs.writes == []
    assert fs.files["/etc/docker/daemon.json"] == fixture("docker_daemon_with_nvidia.json")
    assert not any(call[0] in {"apt-get", "curl", "chmod"} for call in runner.calls)
    final_action_calls = [call for call in runner.calls if call[0] in {"apt-get", "curl", "chmod", "install"}]
    assert final_action_calls == []
    assert outcome.exit_code == 0


def test_dry_run_toolkit_uses_official_repository_commands():
    service, runner, fs, _, _ = _service()
    outcome = service.change("install", "toolkit", dry_run=True, yes=False, log_file="/tmp/install.log")
    rendered = render_change_outcome(outcome)
    assert "https://nvidia.github.io/libnvidia-container/gpgkey" in rendered
    assert "gpg --batch --yes --dearmor" in rendered
    assert "nvidia-container-toolkit" in rendered
    assert "apt-get update" in rendered
    assert fs.writes == []
    assert not any(call[0] in {"apt-get", "curl", "gpg"} for call in runner.calls)


def test_idempotent_docker_when_packages_and_service_present():
    service, runner, fs, _, _ = _service(installed=docker_packages_installed())
    outcome = service.change("install", "docker", dry_run=True, yes=False)
    plan = outcome.plans[0]
    assert plan.already_satisfied is True
    assert plan.actions == []
    assert not runner.called("apt-get", "install")
    assert fs.writes == []


def test_idempotent_toolkit_when_packages_present():
    service, runner, _, _, _ = _service(installed=toolkit_packages_installed())
    outcome = service.change("install", "toolkit", dry_run=True, yes=False)
    assert outcome.plans[0].already_satisfied is True
    assert not runner.called("apt-get", "install")


def test_idempotent_runtime_when_nvidia_already_configured():
    service, runner, fs, _, _ = _service()
    outcome = service.change("configure", "runtime", dry_run=True, yes=False)
    assert outcome.plans[0].already_satisfied is True
    assert fs.writes == []
    assert not any(call[:2] == ("nvidia-ctk", "runtime") for call in runner.calls)


def test_apply_refused_without_yes_and_without_root():
    service, _runner, fs, _, _ = _service(is_root=False)
    with pytest.raises(SafetyError, match="--yes"):
        service.change("install", "docker", dry_run=False, yes=False)
    assert fs.writes == []
    with pytest.raises(UnsupportedEnvironmentError, match="root"):
        service.change("install", "docker", dry_run=False, yes=True)
    assert fs.writes == []


def test_unsupported_distro_rejected_before_planning():
    runner, fs = build_full_host()
    fs.files["/etc/os-release"] = fixture("os_release_debian_12.txt")
    runtime = make_runtime(runner, fs, is_root=True)
    data = collect_discovery(runner, fs, runtime.config, now=FIXED_NOW, hostname="gpu-01")
    service = InstallationService(
        runner,
        fs,
        runtime.config,
        runtime.adapter(data),
        data,
        package_manager=NoopPackageManager(),
        is_root=True,
        clock=lambda: FIXED_NOW,
    )
    with pytest.raises(UnsupportedEnvironmentError, match="supported"):
        service.change("install", "docker", dry_run=True, yes=False)


def test_driver_plan_refuses_to_replace_working_driver():
    service, runner, _, _, _ = _service()
    outcome = service.change("install", "driver", dry_run=True, yes=False)
    assert outcome.plans[0].already_satisfied is True
    assert "refuses to replace" in outcome.plans[0].warnings[0]
    assert not runner.called("ubuntu-drivers", "install")


def test_driver_plan_when_no_driver_present():
    service, runner, _fs, data, _ = _service()
    data.software.driver.installed = False
    data.software.driver.version = None
    outcome = service.change("install", "driver", dry_run=True, yes=False)
    rendered = render_change_outcome(outcome)
    assert "ubuntu-drivers install" in rendered
    assert "reboot" in rendered
    assert not runner.called("ubuntu-drivers", "install")


def test_driver_unsupported_without_ubuntu_drivers():
    service, runner, _, data, _ = _service()
    data.software.driver.installed = False
    runner.programs.discard("ubuntu-drivers")
    with pytest.raises(ComponentUnsupportedError, match="ubuntu-drivers"):
        service.change("install", "driver", dry_run=True, yes=False)


def test_docker_io_conflict_is_refused():
    service, _, _, _, _ = _service(installed={"docker.io"})
    with pytest.raises(ComponentUnsupportedError, match=r"docker\.io"):
        service.change("install", "docker", dry_run=True, yes=False)


def test_unrecognised_docker_source_requires_force():
    service, _, fs, _, _ = _service()
    fs.files["/etc/apt/sources.list.d/docker.list"] = "deb http://example.invalid/ubuntu stable\n"
    with pytest.raises(SafetyError, match="unrecognised"):
        service.change("install", "docker", dry_run=True, yes=False)
    outcome = service.change("install", "docker", dry_run=True, yes=False, force=True)
    rendered = render_change_outcome(outcome)
    assert outcome.plans[0].actions
    assert "backup /etc/apt/sources.list.d/docker.list" in rendered
    assert fs.writes == []


def test_dcgm_package_uses_reported_cuda_major_and_refuses_missing_candidate():
    service, _, _, _, _ = _service()
    outcome = service.change("install", "dcgm", dry_run=True, yes=False)
    assert "datacenter-gpu-manager-4-cuda12" in render_change_outcome(outcome)
    service, _, _, _, _ = _service(candidates={})
    with pytest.raises(ComponentUnsupportedError, match="not available"):
        service.change("install", "dcgm", dry_run=True, yes=False)


def test_monitoring_requires_dcgm_and_available_package():
    service, _, _, data, _ = _service()
    data.software.dcgm.installed = False
    with pytest.raises(ComponentUnsupportedError, match="requires DCGM"):
        service.change("install", "monitoring", dry_run=True, yes=False)
    service, _, _, data, _ = _service(candidates={"datacenter-gpu-manager-exporter": "1.0"})
    data.software.dcgm.installed = True
    outcome = service.change("install", "monitoring", dry_run=True, yes=False)
    assert "datacenter-gpu-manager-exporter" in render_change_outcome(outcome)


def test_apply_docker_writes_source_and_logs_append_only():
    runner, fs = build_full_host()
    log_path = "/tmp/gpu-bootstrap-install.log"
    service, runner, fs, _, _ = _service(runner=runner, fs=fs)
    runner.responses[("systemctl", "is-active", "docker")] = result("inactive\n", returncode=3)
    for argv in (
        ("apt-get", "update"),
        (
            "apt-get",
            "install",
            "--yes",
            "--no-install-recommends",
            "ca-certificates",
            "curl",
        ),
        (
            "apt-get",
            "install",
            "--yes",
            "--no-install-recommends",
            "docker-ce",
            "docker-ce-cli",
            "containerd.io",
            "docker-buildx-plugin",
            "docker-compose-plugin",
        ),
        ("curl", "-fsSL", "https://download.docker.com/linux/ubuntu/gpg", "-o", "/etc/apt/keyrings/docker.asc"),
        ("chmod", "a+r", "/etc/apt/keyrings/docker.asc"),
        ("install", "-d", "-m", "0755", "/etc/apt/keyrings"),
        ("systemctl", "enable", "--now", "docker"),
    ):
        runner.responses[argv] = command("")
    outcome = service.change(
        "install",
        "docker",
        dry_run=False,
        yes=True,
        log_file=log_path,
    )
    assert outcome.exit_code == 0
    assert "/etc/apt/sources.list.d/docker.list" in fs.files
    assert "download.docker.com/linux/ubuntu" in fs.files["/etc/apt/sources.list.d/docker.list"]
    assert any(record.status == "written" for record in outcome.results[0].records)
    lines = fs.files[log_path].splitlines()
    assert len(lines) > 3
    events = [json.loads(line) for line in lines]
    assert events[0]["event"] == "plan_started"
    assert events[-1]["event"] == "plan_finished"
    assert any(event.get("event") == "command_finished" for event in events)
    assert all("timestamp" in event for event in events)
    # Append-only: a second run extends the same file.
    previous = len(lines)
    service.change(
        "install",
        "docker",
        dry_run=True,
        yes=True,
        log_file=log_path,
    )
    assert len(fs.files[log_path].splitlines()) > previous


def test_runtime_configure_backup_and_apply_with_command_side_effect():
    runner, fs = build_full_host()
    fs.files.pop("/etc/docker/daemon.json")
    original = fixture("docker_daemon.json")
    fs.files["/etc/docker/daemon.json"] = original
    runner.responses[("systemctl", "restart", "docker")] = command("")
    runner.responses[("nvidia-ctk", "runtime", "configure", "--runtime=docker")] = command("")

    def side_effect(argv, result):
        if argv[:2] == ("nvidia-ctk", "runtime") and result.ok:
            fs.files["/etc/docker/daemon.json"] = json.dumps(
                {
                    "runtimes": {
                        "runc": {"path": "runc"},
                        "nvidia": {"path": "nvidia-container-runtime", "args": []},
                    },
                    "log-driver": "json-file",
                    "log-opts": {"max-size": "100m"},
                }
            )

    runner.on_run = side_effect
    service, _, _, _, _ = _service(runner=runner, fs=fs)
    outcome = service.change("configure", "runtime", dry_run=False, yes=True, log_file="/tmp/install.log")
    assert outcome.exit_code == 0
    backup_path = "/etc/docker/daemon.json.gpu-bootstrap.20261128T000000Z.bak"
    assert fs.files[backup_path] == original
    configured = json.loads(fs.files["/etc/docker/daemon.json"])
    assert configured["runtimes"]["nvidia"]["path"] == "nvidia-container-runtime"
    assert runner.called("systemctl", "restart", "docker")


def test_runtime_configure_restores_backup_on_failure():
    runner, fs = build_full_host()
    original = fixture("docker_daemon.json")
    fs.files["/etc/docker/daemon.json"] = original

    def failing_side_effect(argv, result):
        if argv[:2] == ("nvidia-ctk", "runtime"):
            fs.files["/etc/docker/daemon.json"] = "{broken"

    runner.on_run = failing_side_effect
    runner.responses[("nvidia-ctk", "runtime", "configure", "--runtime=docker")] = result(
        "cannot configure", returncode=1, stderr="boom"
    )
    service, _, _, _, _ = _service(runner=runner, fs=fs)
    with pytest.raises(Exception, match="failed"):
        service.change("configure", "runtime", dry_run=False, yes=True, log_file="/tmp/install.log")
    assert fs.files["/etc/docker/daemon.json"] == original
    assert any("gpu-bootstrap" in path for path in fs.files)


def test_invalid_daemon_json_requires_force_and_backs_up():
    service, _runner, fs, _, _ = _service()
    fs.files["/etc/docker/daemon.json"] = fixture("docker_daemon_invalid.json")
    with pytest.raises(SafetyError, match="not valid JSON"):
        service.change("configure", "runtime", dry_run=True, yes=False)
    outcome = service.change("configure", "runtime", dry_run=True, yes=False, force=True)
    rendered = render_change_outcome(outcome)
    assert "backup /etc/docker/daemon.json" in rendered
    assert "replace invalid Docker configuration" in rendered
    assert fs.writes == []


def test_runtime_restore_validates_backup_and_writes_target():
    service, runner, fs, _, _ = _service()
    backup = "/etc/docker/daemon.json.gpu-bootstrap.20260101T000000Z.bak"
    source = fixture("docker_daemon.json")
    fs.files[backup] = source
    fs.files["/etc/docker/daemon.json"] = fixture("docker_daemon_with_nvidia.json")
    runner.responses[("systemctl", "restart", "docker")] = command("")
    outcome = service.change(
        "configure",
        "runtime",
        dry_run=False,
        yes=True,
        log_file="/tmp/install.log",
        restore_docker_config=backup,
    )
    assert outcome.exit_code == 0
    assert fs.files["/etc/docker/daemon.json"] == source


def test_restore_rejects_invalid_backup():
    service, _, fs, _, _ = _service()
    fs.files["/backup.json"] = "{not json"
    with pytest.raises(SafetyError, match="not valid JSON"):
        service.change(
            "configure",
            "runtime",
            dry_run=True,
            yes=False,
            restore_docker_config="/backup.json",
        )


def test_config_services_idempotent():
    service, runner, _, _, _ = _service(
        installed={
            "datacenter-gpu-manager-4-cuda12",
            "datacenter-gpu-manager-exporter",
        }
    )
    for component in ("dcgm", "monitoring"):
        outcome = service.change("configure", component, dry_run=True, yes=False)
        assert outcome.plans[0].already_satisfied is True
        assert outcome.plans[0].actions == []
    assert not runner.called("systemctl", "enable", "--now", "nvidia-dcgm")


def test_config_services_enable_when_inactive():
    service, runner, _, _, _ = _service(
        installed={
            "datacenter-gpu-manager-4-cuda12",
            "datacenter-gpu-manager-exporter",
        }
    )
    runner.responses[("systemctl", "is-active", "nvidia-dcgm")] = result("inactive\n", returncode=3)
    outcome = service.change("configure", "dcgm", dry_run=True, yes=False)
    assert "systemctl enable --now nvidia-dcgm" in render_change_outcome(outcome)


def test_rollback_guidance_is_safe_and_not_executed():
    service, runner, fs, _, _ = _service()
    text = service.rollback_text("configure", "runtime")
    assert "Rollback guidance" in text
    assert "systemctl restart docker" in text
    driver = service.rollback_text("install", "driver")
    assert "not automated" in driver
    assert fs.writes == []
    assert not runner.called("systemctl", "restart", "docker")


def test_all_components_install_dry_run_includes_dependencies_and_skips_nothing():
    service, runner, _, _, _ = _service()
    runner.responses[("systemctl", "is-active", "docker")] = result("inactive\n", returncode=3)
    outcome = service.change("install", None, dry_run=True, yes=False)
    assert [plan.component for plan in outcome.plans] == [
        "docker",
        "toolkit",
        "dcgm",
        "monitoring",
    ]
    assert outcome.skipped == []
    assert outcome.exit_code == 0


def test_all_components_surfaces_unsupported_as_warning_exit_two():
    service, _, _, data, _ = _service(candidates={})
    data.software.dcgm.installed = False
    outcome = service.change("install", None, dry_run=True, yes=False)
    assert [skip.component for skip in outcome.skipped] == ["dcgm", "monitoring"]
    assert outcome.exit_code == 2
    assert "UNSUPPORTED" in render_change_outcome(outcome)


def test_runtime_configure_verifies_nvidia_runtime_and_restores_on_missing():
    runner, fs = build_full_host()
    original = fixture("docker_daemon.json")
    fs.files["/etc/docker/daemon.json"] = original
    runner.responses[("nvidia-ctk", "runtime", "configure", "--runtime=docker")] = command("")

    def writes_without_nvidia(argv, result):
        if argv[:2] == ("nvidia-ctk", "runtime") and result.ok:
            fs.files["/etc/docker/daemon.json"] = json.dumps({"runtimes": {"runc": {"path": "runc"}}})

    runner.on_run = writes_without_nvidia
    service, _, _, _, _ = _service(runner=runner, fs=fs)
    with pytest.raises(SafetyError, match=r"runtimes\.nvidia"):
        service.change("configure", "runtime", dry_run=False, yes=True, log_file="/tmp/install.log")
    assert fs.files["/etc/docker/daemon.json"] == original
    assert any("gpu-bootstrap" in path for path in fs.files)


def test_apply_fails_closed_when_installation_log_is_unwritable():
    class UnwritableLogFS(FakeFileSystem):
        def append_text(self, path, content, *, mode=0o644, create_parents=True):
            raise OSError("read-only filesystem")

    runner, fs = build_full_host()
    locked_fs = UnwritableLogFS(files=dict(fs.files), directories=set(fs.directories))
    service, _, _, _, _ = _service(runner=runner, fs=locked_fs)
    with pytest.raises(InstallationError, match="installation log"):
        service.change("install", "docker", dry_run=False, yes=True, log_file="/var/log/locked.log")
    assert locked_fs.writes == []


def test_docker_plan_exact_action_sequence():
    service, runner, _, _, _ = _service()
    runner.responses[("systemctl", "is-active", "docker")] = result("inactive\n", returncode=3)
    outcome = service.change("install", "docker", dry_run=True, yes=False)
    renders = [action.render for action in outcome.plans[0].actions]
    assert renders == [
        "install -d -m 0755 /etc/apt/keyrings",
        "curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc",
        "chmod a+r /etc/apt/keyrings/docker.asc",
        "write /etc/apt/sources.list.d/docker.list",
        "DEBIAN_FRONTEND=noninteractive apt-get update",
        "DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends ca-certificates curl",
        "DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends "
        "docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin",
        "systemctl enable --now docker",
    ]


def test_toolkit_plan_exact_action_sequence():
    service, _, _, _, _ = _service()
    outcome = service.change("install", "toolkit", dry_run=True, yes=False)
    renders = [action.render for action in outcome.plans[0].actions]
    assert renders == [
        "DEBIAN_FRONTEND=noninteractive apt-get update",
        "DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends ca-certificates curl gnupg2",
        "curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey -o "
        "/tmp/gpu-bootstrap-nvidia-container-toolkit.gpgkey",
        "gpg --batch --yes --dearmor --output "
        "/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg "
        "/tmp/gpu-bootstrap-nvidia-container-toolkit.gpgkey",
        "rm -f /tmp/gpu-bootstrap-nvidia-container-toolkit.gpgkey",
        "write /etc/apt/sources.list.d/nvidia-container-toolkit.list",
        "DEBIAN_FRONTEND=noninteractive apt-get update",
        "DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends "
        "nvidia-container-toolkit nvidia-container-toolkit-base "
        "libnvidia-container-tools libnvidia-container1",
    ]
