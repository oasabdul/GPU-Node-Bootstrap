"""Installation/configuration orchestration with safety and idempotency."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from gpu_node_bootstrap.config import GpuBootstrapConfig
from gpu_node_bootstrap.domain.models import DiscoveryData
from gpu_node_bootstrap.errors import (
    ComponentUnsupportedError,
    SafetyError,
    UnsupportedEnvironmentError,
    UsageError,
)
from gpu_node_bootstrap.installation.apt import AptPackageManager, PackageManager
from gpu_node_bootstrap.installation.components import (
    InstallerContext,
    dcgm_package_name,
    plan_dcgm,
    plan_dcgm_config,
    plan_docker,
    plan_driver,
    plan_monitoring,
    plan_monitoring_config,
    plan_restore_docker_config,
    plan_runtime_config,
    plan_toolkit,
    render_rollback,
    rollback_steps,
)
from gpu_node_bootstrap.installation.logger import InstallationLogger
from gpu_node_bootstrap.installation.plan import (
    ExecutionResult,
    InstallationPlan,
    PlanExecutor,
)
from gpu_node_bootstrap.platform.distro import DistroAdapter
from gpu_node_bootstrap.platform.filesystem import FileSystem
from gpu_node_bootstrap.platform.runner import CommandRunner

INSTALL_COMPONENTS = ("docker", "toolkit", "dcgm", "monitoring")
INSTALL_ALL_EXCLUDES = ("driver",)
CONFIGURE_COMPONENTS = ("runtime", "dcgm", "monitoring")
ALL_COMPONENTS = ("driver", *INSTALL_COMPONENTS)
ChangeKind = Literal["install", "configure"]


@dataclass(frozen=True)
class SkippedComponent:
    component: str
    message: str
    remediation: str | None


@dataclass
class ChangeOutcome:
    kind: ChangeKind
    dry_run: bool
    results: list[ExecutionResult] = field(default_factory=list)
    plans: list[InstallationPlan] = field(default_factory=list)
    skipped: list[SkippedComponent] = field(default_factory=list)
    log_path: str | None = None
    log_warning: str | None = None

    @property
    def exit_code(self) -> int:
        return 2 if self.skipped else 0


class InstallationService:
    def __init__(
        self,
        runner: CommandRunner,
        fs: FileSystem,
        config: GpuBootstrapConfig,
        adapter: DistroAdapter,
        data: DiscoveryData,
        *,
        package_manager: PackageManager | None = None,
        is_root: bool = False,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.runner = runner
        self.fs = fs
        self.config = config
        self.adapter = adapter
        self.data = data
        self.package_manager = package_manager or AptPackageManager(runner)
        self.is_root = is_root
        self.clock = clock or (lambda: datetime.now(UTC))

    def change(
        self,
        kind: ChangeKind,
        component: str | None,
        *,
        dry_run: bool,
        yes: bool,
        force: bool = False,
        no_restart: bool = False,
        log_file: str | None = None,
        restore_docker_config: str | None = None,
    ) -> ChangeOutcome:
        if not dry_run and not yes:
            raise SafetyError("refusing to apply changes without --yes; the default is --dry-run")
        if not dry_run and not self.is_root:
            raise UnsupportedEnvironmentError("applying changes requires root; run with sudo or use --dry-run")
        self._require_supported_platform()
        components = self._selected_components(kind, component)

        logger = InstallationLogger(
            log_file or self.config.spec.install.log_file,
            self.fs,
            clock=self.clock,
            strict=not dry_run,
        )
        executor = PlanExecutor(
            self.runner,
            self.fs,
            logger,
            dry_run=dry_run,
            clock=self.clock,
        )
        context = InstallerContext(
            runner=self.runner,
            fs=self.fs,
            config=self.config,
            adapter=self.adapter,
            data=self.data,
            package_manager=self.package_manager,
            force=force,
            no_restart=no_restart,
        )
        outcome = ChangeOutcome(kind=kind, dry_run=dry_run, log_path=logger.path)
        for name in components:
            if restore_docker_config and name != "runtime":
                continue
            try:
                plan = self._build_plan(
                    kind,
                    name,
                    context,
                    restore_docker_config=restore_docker_config,
                )
            except ComponentUnsupportedError as exc:
                if component is not None:
                    raise
                outcome.skipped.append(SkippedComponent(name, str(exc), exc.remediation))
                continue
            outcome.plans.append(plan)
            result = executor.execute(plan)
            outcome.results.append(result)
            if not dry_run:
                self._mark_changed(name)
            elif name == "dcgm" and (plan.actions or plan.already_satisfied):
                # Simulate the dependency for the rest of the dry-run plan only.
                self.data.software.dcgm.installed = True
        outcome.log_warning = logger.disabled_reason
        return outcome

    def rollback_text(self, kind: ChangeKind, component: str | None) -> str:
        self._require_supported_platform()
        components = self._selected_components(kind, component)
        context = InstallerContext(
            runner=self.runner,
            fs=self.fs,
            config=self.config,
            adapter=self.adapter,
            data=self.data,
            package_manager=self.package_manager,
        )
        blocks: list[str] = []
        for name in components:
            package = None
            exporter = None
            if name == "dcgm":
                try:
                    package = dcgm_package_name(context)
                except ComponentUnsupportedError:
                    package = None
            if name == "monitoring":
                exporter = self.config.spec.install.dcgm_exporter_package
            steps = rollback_steps(name, context, package=package, exporter_package=exporter)
            blocks.append(render_rollback(name, steps))
        heading = "Rollback guidance (no changes were made; review before executing):\n"
        return heading + "\n\n".join(blocks)

    def _require_supported_platform(self) -> None:
        decision = self.adapter.support()
        if decision.status != "ok":
            raise UnsupportedEnvironmentError(f"{decision.message}. {decision.remediation or ''}".strip())

    def _selected_components(self, kind: ChangeKind, component: str | None) -> tuple[str, ...]:
        allowed = INSTALL_COMPONENTS if kind == "install" else CONFIGURE_COMPONENTS
        if component is not None:
            if kind == "install" and component not in ALL_COMPONENTS:
                raise UsageError(
                    f"unknown install component {component!r}; choose from driver, {', '.join(INSTALL_COMPONENTS)}"
                )
            if kind == "configure" and component not in CONFIGURE_COMPONENTS:
                raise UsageError(
                    f"unknown configure component {component!r}; choose from {', '.join(CONFIGURE_COMPONENTS)}"
                )
            return (component,)
        return tuple(allowed)

    def _build_plan(
        self,
        kind: ChangeKind,
        name: str,
        context: InstallerContext,
        *,
        restore_docker_config: str | None = None,
    ) -> InstallationPlan:
        if kind == "install":
            if name == "driver":
                return plan_driver(context)
            if name == "docker":
                return plan_docker(context)
            if name == "toolkit":
                return plan_toolkit(context)
            if name == "dcgm":
                return plan_dcgm(context)
            if name == "monitoring":
                return plan_monitoring(context)
        else:
            if name == "runtime":
                if restore_docker_config:
                    return plan_restore_docker_config(context, restore_docker_config)
                return plan_runtime_config(context)
            if name == "dcgm":
                return plan_dcgm_config(context)
            if name == "monitoring":
                return plan_monitoring_config(context)
        raise UsageError(f"unsupported {kind} component: {name}")

    def _mark_changed(self, component: str) -> None:
        if component == "driver":
            self.data.software.driver.installed = True
        elif component == "docker":
            self.data.software.docker.installed = True
        elif component == "toolkit":
            self.data.software.container_toolkit.installed = True
        elif component == "dcgm":
            self.data.software.dcgm.installed = True
        elif component == "monitoring":
            self.data.software.dcgm_exporter.installed = True
        elif component == "runtime":
            self.data.software.docker_gpu_runtime.installed = True


def render_change_outcome(outcome: ChangeOutcome) -> str:
    mode = "DRY RUN (no changes were made)" if outcome.dry_run else "APPLIED"
    lines = [f"{outcome.kind.upper()} {mode}", "=" * (len(outcome.kind) + len(mode) + 1)]
    for plan, result in zip(outcome.plans, outcome.results, strict=False):
        lines.append("")
        lines.append(f"Component: {plan.component} — {plan.title}")
        if plan.already_satisfied and not result.records:
            lines.append("  Already satisfied; no changes required.")
        for record in result.records:
            marker = {
                "planned": "plan",
                "ok": "ok",
                "failed": "failed",
                "skipped": "skip",
                "backed_up": "backup",
                "written": "write",
            }[record.status]
            lines.append(f"  [{marker}] {record.command}")
            if record.description and record.description != record.command:
                lines.append(f"         {record.description}")
            if record.detail:
                lines.append(f"         {record.detail}")
        for warning in result.warnings:
            lines.append(f"  note: {warning}")
        if result.backup_paths:
            lines.append("  backups: " + ", ".join(result.backup_paths))
    for skipped in outcome.skipped:
        lines.append("")
        lines.append(f"Component: {skipped.component} — UNSUPPORTED")
        lines.append(f"  {skipped.message}")
        if skipped.remediation:
            lines.append(f"  remediation: {skipped.remediation}")
    if outcome.log_path:
        lines.append("")
        log_line = f"Installation log: {outcome.log_path}"
        if outcome.log_warning:
            log_line += f" (unavailable: {outcome.log_warning})"
        lines.append(log_line)
    return "\n".join(lines) + "\n"
