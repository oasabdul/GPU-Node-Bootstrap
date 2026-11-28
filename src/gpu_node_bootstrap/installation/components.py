"""Component planners for installation and configuration.

Every planner is idempotent: it queries current state first and emits only the
actions needed. Package names come from NVIDIA, Ubuntu, and Docker
documentation; unsupported components are reported rather than guessed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from gpu_node_bootstrap.config import GpuBootstrapConfig
from gpu_node_bootstrap.discovery.parsing import parse_ubuntu_drivers
from gpu_node_bootstrap.discovery.system import PROBE_ENV
from gpu_node_bootstrap.domain.models import DiscoveryData
from gpu_node_bootstrap.errors import ComponentUnsupportedError, SafetyError
from gpu_node_bootstrap.installation.apt import (
    PackageManager,
    apt_install_action,
    apt_update_action,
)
from gpu_node_bootstrap.installation.plan import (
    BackupAction,
    CommandAction,
    DockerRuntimeConfigureAction,
    FileAction,
    InstallationPlan,
    RestoreDockerConfigAction,
    RollbackStep,
)
from gpu_node_bootstrap.platform.distro import DistroAdapter
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.platform.runner import CommandRunner, render_command

DOCKER_PACKAGES = (
    "docker-ce",
    "docker-ce-cli",
    "containerd.io",
    "docker-buildx-plugin",
    "docker-compose-plugin",
)
TOOLKIT_PACKAGES = (
    "nvidia-container-toolkit",
    "nvidia-container-toolkit-base",
    "libnvidia-container-tools",
    "libnvidia-container1",
)
TOOLKIT_PREREQUISITES = ("ca-certificates", "curl", "gnupg2")


@dataclass(frozen=True)
class InstallerContext:
    runner: CommandRunner
    fs: FileSystem
    config: GpuBootstrapConfig
    adapter: DistroAdapter
    data: DiscoveryData
    package_manager: PackageManager
    force: bool = False
    no_restart: bool = False


def _systemd_state(ctx: InstallerContext, unit: str) -> tuple[bool | None, bool | None]:
    enabled = ctx.runner.run(["systemctl", "is-enabled", unit], timeout=10.0, env=PROBE_ENV)
    active = ctx.runner.run(["systemctl", "is-active", unit], timeout=10.0, env=PROBE_ENV)
    enabled_state = enabled.stdout.strip() == "enabled" if enabled.ok else None
    active_state = active.stdout.strip() == "active" if active.ok else None
    return enabled_state, active_state


def _ensure_docker_config_readable(ctx: InstallerContext) -> str:
    path = ctx.config.spec.install.docker_config_file
    if not ctx.fs.exists(path):
        return "{}"
    content = ctx.fs.read_text(path)
    if content is None:
        raise SafetyError(f"cannot read {path}; refusing to modify an unreadable Docker configuration")
    return content


def _source_configured(content: str, needle: str) -> bool:
    return needle in content and "signed-by=" in content


def _docker_source_content(ctx: InstallerContext) -> str:
    arch = ctx.adapter.apt_architecture()
    codename = ctx.adapter.info.codename
    if not arch or not codename:
        raise ComponentUnsupportedError(
            "docker",
            "cannot determine Ubuntu architecture/codename for the Docker repository",
            "Use Ubuntu 22.04/24.04 with /etc/os-release VERSION_CODENAME present.",
        )
    keyring = ctx.config.spec.install.docker_keyring_file
    url = ctx.adapter.official_links.docker_repo
    return (
        "# Managed by gpu-node-bootstrap; official Docker repository\n"
        f"deb [arch={arch} signed-by={keyring}] {url} {codename} stable\n"
    )


def _toolkit_source_content(ctx: InstallerContext) -> str:
    arch = ctx.adapter.apt_architecture()
    if not arch:
        raise ComponentUnsupportedError(
            "toolkit",
            "cannot determine apt architecture for the NVIDIA Container Toolkit repository",
            "Use Ubuntu 22.04/24.04 on x86_64 or aarch64.",
        )
    keyring = ctx.config.spec.install.toolkit_keyring_file
    return (
        "# Managed by gpu-node-bootstrap; official NVIDIA Container Toolkit repository\n"
        f"deb [signed-by={keyring}] https://nvidia.github.io/libnvidia-container/stable/deb/{arch} /\n"
    )


def plan_driver(ctx: InstallerContext) -> InstallationPlan:
    component = "driver"
    if ctx.data.software.driver.installed:
        return InstallationPlan(
            component=component,
            title="NVIDIA driver",
            already_satisfied=True,
            warnings=[
                f"driver {ctx.data.software.driver.version or ''} is already loaded; "
                "gpu-node-bootstrap refuses to replace a working driver automatically".strip()
            ],
            rollback=rollback_steps(component, ctx),
        )
    tool = ctx.runner.which(ctx.config.spec.install.driver_tool)
    if tool is None:
        raise ComponentUnsupportedError(
            component,
            f"{ctx.config.spec.install.driver_tool} was not found; cannot select a recommended driver safely",
            "Install ubuntu-drivers-common from Ubuntu or review "
            "https://ubuntu.com/server/docs/nvidia-drivers-installation",
        )
    query = ctx.runner.run([ctx.config.spec.install.driver_tool, "devices"], timeout=60.0, env=PROBE_ENV)
    if not query.ok:
        raise ComponentUnsupportedError(
            component,
            f"ubuntu-drivers devices failed: {query.failure_summary()}",
            "Review https://ubuntu.com/server/docs/nvidia-drivers-installation",
        )
    recommendation = parse_ubuntu_drivers(query.stdout)
    if recommendation.recommended is None:
        raise ComponentUnsupportedError(
            component,
            "ubuntu-drivers did not report a recommended driver",
            "Check 'ubuntu-drivers devices' output and the server's GPU support list.",
        )
    plan = InstallationPlan(
        component=component,
        title="NVIDIA driver",
        actions=[
            CommandAction(
                description=f"install recommended NVIDIA driver ({recommendation.recommended})",
                argv=(ctx.config.spec.install.driver_tool, "install"),
                timeout=1800.0,
            )
        ],
        warnings=[
            "Driver installation can interrupt display/GPU workloads and normally requires a reboot.",
            "No driver packages are purged or downgraded automatically.",
        ],
        rollback=rollback_steps(component, ctx),
    )
    return plan


def plan_docker(ctx: InstallerContext) -> InstallationPlan:
    component = "docker"
    docker_installed = ctx.package_manager.is_installed("docker.io")
    if docker_installed:
        raise ComponentUnsupportedError(
            component,
            "Ubuntu's docker.io package is installed; refusing to replace it with Docker CE",
            "Remove docker.io explicitly or continue managing Docker outside gpu-node-bootstrap.",
        )
    missing_docker = [package for package in DOCKER_PACKAGES if ctx.package_manager.is_installed(package) is not True]
    missing_prereqs = [
        package for package in ("ca-certificates", "curl") if ctx.package_manager.is_installed(package) is not True
    ]
    actions: list = []
    warnings: list[str] = []
    keyring = ctx.config.spec.install.docker_keyring_file
    source_file = ctx.config.spec.install.docker_source_file
    key_missing = not ctx.fs.exists(keyring)
    source_content = _docker_source_content(ctx)
    source_missing = not ctx.fs.exists(source_file)
    source_needs_rewrite = False
    if not source_missing:
        existing = ctx.fs.read_text(source_file)
        if existing is None:
            raise SafetyError(f"cannot read {source_file}; refusing to modify it")
        if not _source_configured(existing, "download.docker.com/linux/ubuntu"):
            if not ctx.force:
                raise SafetyError(
                    f"{source_file} contains an unrecognised Docker repository; "
                    "refusing to overwrite without --force (a backup will be made)"
                )
            source_needs_rewrite = True

    if missing_docker or missing_prereqs:
        if key_missing or source_missing or source_needs_rewrite:
            actions.append(
                CommandAction(
                    description="ensure Docker apt keyring directory exists",
                    argv=("install", "-d", "-m", "0755", "/etc/apt/keyrings"),
                )
            )
            if key_missing:
                actions.extend(
                    [
                        CommandAction(
                            description="download official Docker repository signing key",
                            argv=(
                                "curl",
                                "-fsSL",
                                ctx.adapter.official_links.docker_key,
                                "-o",
                                keyring,
                            ),
                            timeout=60.0,
                        ),
                        CommandAction(
                            description="make Docker signing key readable by apt",
                            argv=("chmod", "a+r", keyring),
                        ),
                    ]
                )
            if source_needs_rewrite:
                actions.append(
                    BackupAction(
                        description="back up the existing unrecognised Docker apt source",
                        path=source_file,
                    )
                )
            if source_missing or source_needs_rewrite:
                actions.append(
                    FileAction(
                        description="write official Docker apt source",
                        path=source_file,
                        content=source_content,
                    )
                )
        actions.append(apt_update_action())
        if missing_prereqs:
            actions.append(apt_install_action(missing_prereqs, "install Docker repository prerequisites"))
        if missing_docker:
            actions.append(apt_install_action(missing_docker, "install Docker Engine packages"))
        warnings.append(
            "Docker CE and its repository are installed from download.docker.com; "
            "review the Docker security documentation before production use."
        )

    enabled, active = _systemd_state(ctx, "docker")
    if not (enabled and active):
        actions.append(
            CommandAction(
                description="enable and start Docker",
                argv=("systemctl", "enable", "--now", "docker"),
                timeout=120.0,
            )
        )
    if not actions:
        return InstallationPlan(
            component=component,
            title="Docker Engine",
            already_satisfied=True,
            rollback=rollback_steps(component, ctx),
        )
    return InstallationPlan(
        component=component,
        title="Docker Engine",
        actions=actions,
        warnings=warnings,
        rollback=rollback_steps(component, ctx),
    )


def plan_toolkit(ctx: InstallerContext) -> InstallationPlan:
    component = "toolkit"
    missing_packages = [
        package for package in TOOLKIT_PACKAGES if ctx.package_manager.is_installed(package) is not True
    ]
    if not missing_packages:
        return InstallationPlan(
            component=component,
            title="NVIDIA Container Toolkit",
            already_satisfied=True,
            warnings=[
                "toolkit packages are installed; run "
                "'gpu-bootstrap configure --component runtime --yes' to register Docker."
            ],
            rollback=rollback_steps(component, ctx),
        )
    missing_prereqs = [
        package for package in TOOLKIT_PREREQUISITES if ctx.package_manager.is_installed(package) is not True
    ]
    keyring = ctx.config.spec.install.toolkit_keyring_file
    source_file = ctx.config.spec.install.toolkit_source_file
    key_missing = not ctx.fs.exists(keyring)
    source_missing = not ctx.fs.exists(source_file)
    source_needs_rewrite = False
    if not source_missing:
        existing = ctx.fs.read_text(source_file)
        if existing is None:
            raise SafetyError(f"cannot read {source_file}; refusing to modify it")
        if not _source_configured(existing, "nvidia.github.io/libnvidia-container/stable/deb"):
            if not ctx.force:
                raise SafetyError(
                    f"{source_file} contains an unrecognised NVIDIA toolkit repository; "
                    "refusing to overwrite without --force (a backup will be made)"
                )
            source_needs_rewrite = True

    actions: list = []
    if missing_prereqs:
        actions.append(apt_update_action("refresh apt before repository prerequisites"))
        actions.append(apt_install_action(missing_prereqs, "install NVIDIA toolkit repository prerequisites"))
    if key_missing:
        temp_key = "/tmp/gpu-bootstrap-nvidia-container-toolkit.gpgkey"
        actions.extend(
            [
                CommandAction(
                    description="download official NVIDIA Container Toolkit signing key",
                    argv=(
                        "curl",
                        "-fsSL",
                        "https://nvidia.github.io/libnvidia-container/gpgkey",
                        "-o",
                        temp_key,
                    ),
                    timeout=60.0,
                ),
                CommandAction(
                    description="dearmor NVIDIA Container Toolkit signing key",
                    argv=(
                        "gpg",
                        "--batch",
                        "--yes",
                        "--dearmor",
                        "--output",
                        keyring,
                        temp_key,
                    ),
                    timeout=60.0,
                ),
                CommandAction(
                    description="remove temporary NVIDIA toolkit key file",
                    argv=("rm", "-f", temp_key),
                ),
            ]
        )
    if source_needs_rewrite:
        actions.append(
            BackupAction(
                description="back up the existing unrecognised NVIDIA toolkit apt source",
                path=source_file,
            )
        )
    if source_missing or source_needs_rewrite:
        actions.append(
            FileAction(
                description="write official NVIDIA Container Toolkit apt source",
                path=source_file,
                content=_toolkit_source_content(ctx),
            )
        )
    actions.append(apt_update_action("refresh apt for the NVIDIA toolkit repository"))
    actions.append(
        apt_install_action(
            missing_packages,
            "install NVIDIA Container Toolkit packages",
        )
    )
    return InstallationPlan(
        component=component,
        title="NVIDIA Container Toolkit",
        actions=actions,
        warnings=[
            "Repository package versions are selected by apt; pin versions with apt preferences "
            "if your change process requires it.",
            "Docker runtime registration is a separate configure step.",
        ],
        rollback=rollback_steps(component, ctx),
    )


def _cuda_major(data: DiscoveryData) -> str | None:
    if not data.cuda_version:
        return None
    return data.cuda_version.split(".", 1)[0]


def dcgm_package_name(ctx: InstallerContext) -> str:
    major = _cuda_major(ctx.data)
    if not major:
        raise ComponentUnsupportedError(
            "dcgm",
            "nvidia-smi did not report a CUDA version, so the documented DCGM package suffix is unknown",
            "Verify nvidia-smi and choose the DCGM package documented at "
            "https://docs.nvidia.com/datacenter/dcgm/latest/installation.html",
        )
    return f"datacenter-gpu-manager-4-cuda{major}"


def plan_dcgm(ctx: InstallerContext) -> InstallationPlan:
    component = "dcgm"
    package = dcgm_package_name(ctx)
    if ctx.package_manager.is_installed("datacenter-gpu-manager") is True:
        raise ComponentUnsupportedError(
            component,
            "legacy datacenter-gpu-manager is installed; DCGM 4 migration requires explicit removal",
            "Follow the official migration steps: https://docs.nvidia.com/datacenter/dcgm/latest/installation.html",
        )
    installed = ctx.package_manager.is_installed(package) is True
    if not installed and ctx.package_manager.candidate_version(package) is None:
        raise ComponentUnsupportedError(
            component,
            f"{package} is not available in the configured apt repositories",
            "Configure the NVIDIA CUDA repository for this Ubuntu release and run apt-get update. "
            "Official guide: https://docs.nvidia.com/datacenter/dcgm/latest/installation.html",
        )
    if installed:
        return InstallationPlan(
            component=component,
            title="NVIDIA DCGM",
            already_satisfied=True,
            warnings=["DCGM is installed; run 'gpu-bootstrap configure --component dcgm --yes' to enable the service."],
            rollback=rollback_steps(component, ctx, package=package),
        )
    return InstallationPlan(
        component=component,
        title="NVIDIA DCGM",
        actions=[
            apt_update_action("refresh apt before DCGM installation"),
            apt_install_action(
                [package],
                f"install documented DCGM runtime package {package}",
                recommends=True,
            ),
        ],
        warnings=[
            "DCGM requires a compatible NVIDIA datacenter driver and >=16 GiB host RAM.",
            "The nvidia-dcgm service is enabled by the separate configure step.",
        ],
        rollback=rollback_steps(component, ctx, package=package),
    )


def plan_monitoring(ctx: InstallerContext) -> InstallationPlan:
    component = "monitoring"
    package = ctx.config.spec.install.dcgm_exporter_package
    if not ctx.data.software.dcgm.installed:
        raise ComponentUnsupportedError(
            component,
            "DCGM Exporter requires DCGM on this host; DCGM is not installed",
            "Run 'sudo gpu-bootstrap install --component dcgm --yes' first. "
            "Official guide: "
            "https://docs.nvidia.com/datacenter/dcgm/latest/installation/install-dcgm-exporter.html",
        )
    installed = ctx.package_manager.is_installed(package) is True
    if not installed and ctx.package_manager.candidate_version(package) is None:
        raise ComponentUnsupportedError(
            component,
            f"{package} is not available in the configured apt repositories",
            "Configure the NVIDIA CUDA repository and run apt-get update. Official guide: "
            "https://docs.nvidia.com/datacenter/dcgm/latest/installation/install-dcgm-exporter.html",
        )
    if installed:
        return InstallationPlan(
            component=component,
            title="NVIDIA DCGM Exporter",
            already_satisfied=True,
            warnings=[
                "DCGM Exporter is installed; run 'gpu-bootstrap configure --component "
                "monitoring --yes' to enable the service."
            ],
            rollback=rollback_steps(component, ctx, exporter_package=package),
        )
    return InstallationPlan(
        component=component,
        title="NVIDIA DCGM Exporter",
        actions=[
            apt_update_action("refresh apt before DCGM Exporter installation"),
            apt_install_action(
                [package],
                f"install documented DCGM Exporter package {package}",
                recommends=True,
            ),
        ],
        warnings=[
            "DCGM Exporter exposes a Prometheus endpoint on port 9400; do not expose it publicly.",
            "The nvidia-dcgm-exporter service is enabled by the separate configure step.",
        ],
        rollback=rollback_steps(component, ctx, exporter_package=package),
    )


def _docker_runtime_configured(data: dict) -> tuple[bool, bool]:
    runtimes = data.get("runtimes")
    if not isinstance(runtimes, dict) or "nvidia" not in runtimes:
        return False, False
    entry = runtimes["nvidia"]
    valid = isinstance(entry, dict) and (isinstance(entry.get("path"), str) or isinstance(entry.get("args"), list))
    return True, valid


def plan_runtime_config(ctx: InstallerContext) -> InstallationPlan:
    component = "runtime"
    config_path = ctx.config.spec.install.docker_config_file
    content = _ensure_docker_config_readable(ctx)
    parsed: dict | None = None
    parse_error: str | None = None
    if content.strip():
        try:
            candidate = json.loads(content)
            if isinstance(candidate, dict):
                parsed = candidate
            else:
                parse_error = "root value is not a JSON object"
        except json.JSONDecodeError as exc:
            parse_error = exc.msg
    else:
        parsed = {}

    actions: list = []
    warnings: list[str] = []
    if parse_error:
        if not ctx.force:
            raise SafetyError(
                f"{config_path} is not valid JSON ({parse_error}); refusing to modify it. "
                "Repair it, restore a backup, or pass --force to back up and replace it."
            )
        warnings.append(f"invalid existing {config_path} will be backed up and replaced because --force was set")
        actions.append(
            BackupAction(
                description="back up invalid Docker configuration before replacement",
                path=config_path,
            )
        )
        actions.append(
            FileAction(
                description="replace invalid Docker configuration with an empty JSON object",
                path=config_path,
                content="{}\n",
                backup=False,
            )
        )
        parsed = {}

    already_configured = False
    if parsed is not None:
        present, valid = _docker_runtime_configured(parsed)
        if present and valid:
            already_configured = True
        elif present and not valid and not ctx.force:
            raise SafetyError(
                f"{config_path} has a malformed nvidia runtime entry; "
                "refusing to replace it without --force (a backup will be made)"
            )

    if already_configured:
        return InstallationPlan(
            component=component,
            title="Docker NVIDIA runtime configuration",
            already_satisfied=True,
            warnings=["the nvidia Docker runtime is already registered; no restart is performed"],
            rollback=rollback_steps(component, ctx),
        )

    if ctx.runner.which("nvidia-ctk") is None:
        raise ComponentUnsupportedError(
            component,
            "nvidia-ctk was not found; install the NVIDIA Container Toolkit first",
            "Run 'sudo gpu-bootstrap install --component toolkit --yes'.",
        )
    if ctx.runner.which("docker") is None:
        raise ComponentUnsupportedError(
            component,
            "docker was not found; install Docker Engine before configuring the runtime",
            "Run 'sudo gpu-bootstrap install --component docker --yes'.",
        )
    argv = ["nvidia-ctk", "runtime", "configure", "--runtime=docker"]
    if config_path != "/etc/docker/daemon.json":
        argv.append(f"--config={config_path}")
    actions.append(
        DockerRuntimeConfigureAction(
            description="register the NVIDIA runtime with Docker",
            config_path=config_path,
            argv=tuple(argv),
            env=PROBE_ENV,
        )
    )
    restart_enabled = ctx.config.spec.install.restart_docker and not ctx.no_restart
    if restart_enabled:
        actions.append(
            CommandAction(
                description="restart Docker to apply the NVIDIA runtime",
                argv=("systemctl", "restart", "docker"),
                timeout=120.0,
            )
        )
        warnings.append(
            "Docker will be restarted; running containers are not removed, but in-flight "
            "connections may be interrupted."
        )
    else:
        warnings.append("Docker restart skipped; run 'sudo systemctl restart docker' before using GPUs.")
    return InstallationPlan(
        component=component,
        title="Docker NVIDIA runtime configuration",
        actions=actions,
        warnings=warnings,
        rollback=rollback_steps(component, ctx),
    )


def plan_restore_docker_config(ctx: InstallerContext, backup_source: str) -> InstallationPlan:
    component = "runtime"
    content = ctx.fs.read_text(backup_source)
    if content is None:
        raise SafetyError(f"cannot read Docker config backup: {backup_source}")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise SafetyError(f"backup is not valid JSON: {backup_source}: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise SafetyError(f"backup is not a JSON object: {backup_source}")
    actions: list = [
        RestoreDockerConfigAction(
            description=f"restore Docker configuration from {backup_source}",
            backup_source=backup_source,
            target_path=ctx.config.spec.install.docker_config_file,
        )
    ]
    warnings = ["the current Docker configuration will be backed up before restore"]
    if ctx.config.spec.install.restart_docker and not ctx.no_restart:
        actions.append(
            CommandAction(
                description="restart Docker after configuration restore",
                argv=("systemctl", "restart", "docker"),
                timeout=120.0,
            )
        )
    else:
        warnings.append("Docker restart skipped; run 'sudo systemctl restart docker' manually.")
    return InstallationPlan(
        component=component,
        title="Restore Docker configuration",
        actions=actions,
        warnings=warnings,
        rollback=rollback_steps(component, ctx),
    )


def plan_dcgm_config(ctx: InstallerContext) -> InstallationPlan:
    component = "dcgm"
    package = dcgm_package_name(ctx)
    if ctx.package_manager.is_installed(package) is not True:
        raise ComponentUnsupportedError(
            component,
            "DCGM is not installed; cannot enable nvidia-dcgm",
            "Run 'sudo gpu-bootstrap install --component dcgm --yes'.",
        )
    enabled, active = _systemd_state(ctx, "nvidia-dcgm")
    if enabled and active:
        return InstallationPlan(
            component=component,
            title="DCGM service configuration",
            already_satisfied=True,
            rollback=rollback_steps(component, ctx, package=package),
        )
    return InstallationPlan(
        component=component,
        title="DCGM service configuration",
        actions=[
            CommandAction(
                description="enable and start the nvidia-dcgm service",
                argv=("systemctl", "enable", "--now", "nvidia-dcgm"),
                timeout=120.0,
            )
        ],
        rollback=rollback_steps(component, ctx, package=package),
    )


def plan_monitoring_config(ctx: InstallerContext) -> InstallationPlan:
    component = "monitoring"
    package = ctx.config.spec.install.dcgm_exporter_package
    if ctx.package_manager.is_installed(package) is not True:
        raise ComponentUnsupportedError(
            component,
            "DCGM Exporter is not installed; cannot enable nvidia-dcgm-exporter",
            "Run 'sudo gpu-bootstrap install --component monitoring --yes' after DCGM.",
        )
    enabled, active = _systemd_state(ctx, "nvidia-dcgm-exporter")
    if enabled and active:
        return InstallationPlan(
            component=component,
            title="DCGM Exporter service configuration",
            already_satisfied=True,
            rollback=rollback_steps(component, ctx, exporter_package=package),
        )
    return InstallationPlan(
        component=component,
        title="DCGM Exporter service configuration",
        actions=[
            CommandAction(
                description="enable and start the nvidia-dcgm-exporter service",
                argv=("systemctl", "enable", "--now", "nvidia-dcgm-exporter"),
                timeout=120.0,
            )
        ],
        rollback=rollback_steps(component, ctx, exporter_package=package),
    )


def rollback_steps(
    component: str,
    ctx: InstallerContext,
    *,
    package: str | None = None,
    exporter_package: str | None = None,
) -> list[RollbackStep]:
    if component == "runtime":
        config = ctx.config.spec.install.docker_config_file
        return [
            RollbackStep(
                description="restore the pre-change Docker configuration",
                command=(f"cp {config}.gpu-bootstrap.<timestamp>.bak {config} && systemctl restart docker"),
                warning="pick the backup created immediately before the change; inspect it first",
            ),
            RollbackStep(
                description="or use the built-in restore path",
                command=("gpu-bootstrap configure --component runtime --restore-docker-config <backup> --yes"),
            ),
        ]
    if component == "toolkit":
        packages = " ".join(TOOLKIT_PACKAGES)
        return [
            RollbackStep(
                description="remove NVIDIA Container Toolkit packages",
                command=f"apt-get remove --yes {packages}",
            ),
            RollbackStep(
                description="optionally remove the repository and keyring",
                command=(
                    f"rm -f {ctx.config.spec.install.toolkit_source_file} "
                    f"{ctx.config.spec.install.toolkit_keyring_file} && apt-get update"
                ),
                warning="only remove repository files you know were created for this host",
            ),
        ]
    if component == "dcgm":
        target = package or "datacenter-gpu-manager-4-cuda<major>"
        return [
            RollbackStep(
                description="stop and disable DCGM",
                command="systemctl disable --now nvidia-dcgm",
            ),
            RollbackStep(
                description="remove the DCGM runtime package",
                command=f"apt-get remove --yes {target}",
            ),
        ]
    if component == "monitoring":
        target = exporter_package or ctx.config.spec.install.dcgm_exporter_package
        return [
            RollbackStep(
                description="stop and disable DCGM Exporter",
                command="systemctl disable --now nvidia-dcgm-exporter",
            ),
            RollbackStep(
                description="remove the DCGM Exporter package",
                command=f"apt-get remove --yes {target}",
            ),
        ]
    if component == "docker":
        return [
            RollbackStep(
                description="remove Docker Engine (may remove containers and images)",
                command=(f"systemctl disable --now docker && apt-get remove --yes {' '.join(DOCKER_PACKAGES)}"),
                warning="this is destructive to containers and local images; prefer a host snapshot",
            ),
            RollbackStep(
                description="remove the Docker apt repository/key if no longer wanted",
                command=(
                    f"rm -f {ctx.config.spec.install.docker_source_file} "
                    f"{ctx.config.spec.install.docker_keyring_file} && apt-get update"
                ),
            ),
        ]
    if component == "driver":
        return [
            RollbackStep(
                description="NVIDIA driver rollback is not automated",
                warning=(
                    "gpu-node-bootstrap never purges or downgrades a working driver. "
                    "Use the Ubuntu/NVIDIA driver documentation, a host snapshot, or a "
                    "maintenance window; reinstalling the kernel module may require a reboot."
                ),
            )
        ]
    return []


ROLLBACK_RENDER = {
    "driver": "not automated; see guidance",
    "docker": "remove Docker Engine (destructive)",
    "toolkit": "remove toolkit packages/repository",
    "dcgm": "disable service and remove DCGM package",
    "monitoring": "disable exporter and remove package",
    "runtime": "restore daemon.json backup and restart Docker",
}


def render_rollback(component: str, steps: list[RollbackStep]) -> str:
    lines = [f"Rollback guidance for {component} (printed only; nothing was executed):"]
    for index, step in enumerate(steps, start=1):
        lines.append(f"  {index}. {step.description}")
        if step.command:
            lines.append(f"     $ {step.command}")
        if step.warning:
            lines.append(f"     ! {step.warning}")
    return "\n".join(lines)


def describe_action_command(action: object) -> str:
    render = getattr(action, "render", None)
    if isinstance(render, str):
        return render
    return render_command(("unknown",))
