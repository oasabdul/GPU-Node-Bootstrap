"""Installation action plans and their safe executor.

All system changes are represented as explicit actions. Dry runs only render
them; apply runs execute them in order and stop at the first failure.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from gpu_node_bootstrap.errors import (
    CommandFailedError,
    InstallationError,
    SafetyError,
)
from gpu_node_bootstrap.installation.logger import InstallationLogger
from gpu_node_bootstrap.platform.filesystem import FileSystem, backup_file
from gpu_node_bootstrap.platform.runner import CommandRunner, render_command


@dataclass(frozen=True)
class CommandAction:
    description: str
    argv: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)
    timeout: float = 600.0
    kind: Literal["command"] = "command"

    @property
    def render(self) -> str:
        return render_command(self.argv, self.env)


@dataclass(frozen=True)
class FileAction:
    description: str
    path: str
    content: str
    mode: int = 0o644
    backup: bool = False
    kind: Literal["file"] = "file"

    @property
    def render(self) -> str:
        return f"write {self.path}"


@dataclass(frozen=True)
class BackupAction:
    description: str
    path: str
    kind: Literal["backup"] = "backup"

    @property
    def render(self) -> str:
        return f"backup {self.path}"


@dataclass(frozen=True)
class DockerRuntimeConfigureAction:
    description: str
    config_path: str
    argv: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)
    timeout: float = 120.0
    kind: Literal["docker_runtime"] = "docker_runtime"

    @property
    def render(self) -> str:
        return render_command(self.argv, self.env)


@dataclass(frozen=True)
class RestoreDockerConfigAction:
    description: str
    backup_source: str
    target_path: str
    kind: Literal["restore_docker_config"] = "restore_docker_config"

    @property
    def render(self) -> str:
        return f"restore {self.backup_source} -> {self.target_path}"


Action = CommandAction | FileAction | BackupAction | DockerRuntimeConfigureAction | RestoreDockerConfigAction


@dataclass(frozen=True)
class RollbackStep:
    description: str
    command: str | None = None
    warning: str | None = None


@dataclass
class InstallationPlan:
    component: str
    title: str
    actions: list[Action] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    rollback: list[RollbackStep] = field(default_factory=list)
    already_satisfied: bool = False
    requires_root: bool = True

    @property
    def has_changes(self) -> bool:
        return bool(self.actions)


@dataclass
class ActionRecord:
    description: str
    status: Literal["planned", "ok", "failed", "skipped", "backed_up", "written"]
    command: str
    detail: str | None = None
    exit_code: int | None = None


@dataclass
class ExecutionResult:
    component: str
    dry_run: bool
    records: list[ActionRecord]
    warnings: list[str]
    log_path: str
    log_warning: str | None = None
    backup_paths: list[str] = field(default_factory=list)
    changed: bool = False


class PlanExecutor:
    """Execute or render a plan; never partially ignore a failed action."""

    def __init__(
        self,
        runner: CommandRunner,
        fs: FileSystem,
        logger: InstallationLogger,
        *,
        dry_run: bool,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.runner = runner
        self.fs = fs
        self.logger = logger
        self.dry_run = dry_run
        self.clock = clock or (lambda: datetime.now(UTC))

    def execute(self, plan: InstallationPlan) -> ExecutionResult:
        records: list[ActionRecord] = []
        backups: list[str] = []
        warnings = list(plan.warnings)
        self.logger.log(
            "plan_started",
            component=plan.component,
            dry_run=self.dry_run,
            actions=[action.render for action in plan.actions],
            already_satisfied=plan.already_satisfied,
        )
        for action in plan.actions:
            if self.dry_run:
                record = ActionRecord(
                    description=action.description,
                    status="planned",
                    command=action.render,
                    detail=self._render_detail(action),
                )
                records.append(record)
                self.logger.log(
                    "action",
                    component=plan.component,
                    dry_run=True,
                    status="planned",
                    description=action.description,
                    command=action.render,
                )
                continue
            records.extend(self._execute_action(action, plan, backups))

        if self.logger.disabled_reason:
            warnings.append(f"installation log unavailable ({self.logger.path}): {self.logger.disabled_reason}")
        self.logger.log(
            "plan_finished",
            component=plan.component,
            dry_run=self.dry_run,
            changed=bool(records) and not self.dry_run,
            backups=backups,
        )
        return ExecutionResult(
            component=plan.component,
            dry_run=self.dry_run,
            records=records,
            warnings=warnings,
            log_path=self.logger.path,
            log_warning=self.logger.disabled_reason,
            backup_paths=backups,
            changed=bool(plan.actions) and not self.dry_run,
        )

    def _execute_action(self, action: Action, plan: InstallationPlan, backups: list[str]) -> list[ActionRecord]:
        if isinstance(action, CommandAction):
            return [self._run_command(action, plan)]
        if isinstance(action, FileAction):
            return self._write_file(action, plan, backups)
        if isinstance(action, BackupAction):
            return [self._backup(action.path, action.description, plan, backups)]
        if isinstance(action, DockerRuntimeConfigureAction):
            return self._configure_docker_runtime(action, plan, backups)
        if isinstance(action, RestoreDockerConfigAction):
            return self._restore_docker_config(action, plan, backups)
        raise InstallationError(f"unknown action kind: {type(action)!r}")

    def _run_command(self, action: CommandAction, plan: InstallationPlan) -> ActionRecord:
        self.logger.log(
            "command_started",
            component=plan.component,
            dry_run=False,
            description=action.description,
            command=action.render,
        )
        result = self.runner.run(
            action.argv,
            timeout=action.timeout,
            env=action.env or None,
        )
        if not result.ok:
            self.logger.log(
                "command_failed",
                component=plan.component,
                status="failed",
                description=action.description,
                command=action.render,
                returncode=result.returncode,
                error=result.failure_summary(),
            )
            raise CommandFailedError(
                action.description,
                action.render,
                result.failure_summary(),
            )
        self.logger.log(
            "command_finished",
            component=plan.component,
            status="ok",
            description=action.description,
            command=action.render,
            returncode=result.returncode,
        )
        return ActionRecord(
            description=action.description,
            status="ok",
            command=action.render,
            exit_code=result.returncode,
        )

    def _write_file(self, action: FileAction, plan: InstallationPlan, backups: list[str]) -> list[ActionRecord]:
        records: list[ActionRecord] = []
        if action.backup and self.fs.exists(action.path):
            records.append(self._backup(action.path, action.description, plan, backups))
        self.logger.log(
            "file_started",
            component=plan.component,
            status="started",
            description=action.description,
            path=action.path,
            mode=oct(action.mode),
        )
        try:
            self.fs.write_text(action.path, action.content, mode=action.mode)
        except OSError as exc:
            self.logger.log(
                "file_failed",
                component=plan.component,
                status="failed",
                path=action.path,
                error=str(exc),
            )
            raise InstallationError(f"failed to write {action.path}: {exc}") from exc
        self.logger.log(
            "file_finished",
            component=plan.component,
            status="ok",
            path=action.path,
        )
        records.append(
            ActionRecord(
                description=action.description,
                status="written",
                command=f"write {action.path}",
                detail=f"mode {oct(action.mode)}",
            )
        )
        return records

    def _backup(
        self,
        path: str,
        description: str,
        plan: InstallationPlan,
        backups: list[str],
    ) -> ActionRecord:
        try:
            destination = backup_file(self.fs, path, self.clock())
        except OSError as exc:
            raise InstallationError(f"failed to back up {path}: {exc}") from exc
        if destination:
            backups.append(destination)
            self.logger.log(
                "backup_created",
                component=plan.component,
                status="ok",
                source=path,
                backup=destination,
            )
            return ActionRecord(
                description=f"backup before {description}",
                status="backed_up",
                command=f"backup {path} -> {destination}",
                detail=destination,
            )
        return ActionRecord(
            description=f"backup before {description}",
            status="skipped",
            command=f"backup {path}",
            detail="source did not exist",
        )

    def _configure_docker_runtime(
        self,
        action: DockerRuntimeConfigureAction,
        plan: InstallationPlan,
        backups: list[str],
    ) -> list[ActionRecord]:
        records: list[ActionRecord] = []
        backup_destination: str | None = None
        if self.fs.exists(action.config_path):
            backup_record = self._backup(action.config_path, action.description, plan, backups)
            records.append(backup_record)
            backup_destination = backup_record.detail
        self.logger.log(
            "command_started",
            component=plan.component,
            status="started",
            command=action.render,
        )
        result = self.runner.run(action.argv, timeout=action.timeout, env=action.env or None)
        if not result.ok:
            restored = self._restore_if_possible(backup_destination, action.config_path)
            self.logger.log(
                "command_failed",
                component=plan.component,
                status="failed",
                command=action.render,
                returncode=result.returncode,
                error=result.failure_summary(),
                restored=restored,
            )
            raise CommandFailedError(action.description, action.render, result.failure_summary())
        content = self.fs.read_text(action.config_path)
        try:
            data = json.loads(content or "")
        except json.JSONDecodeError as exc:
            restored = self._restore_if_possible(backup_destination, action.config_path)
            self.logger.log(
                "config_validation_failed",
                component=plan.component,
                status="failed",
                path=action.config_path,
                error=str(exc),
                restored=restored,
            )
            raise SafetyError(
                f"{action.config_path} is not valid JSON after nvidia-ctk; "
                f"{'restored backup' if restored else 'no backup was available'}"
            ) from exc
        if not isinstance(data, dict):
            restored = self._restore_if_possible(backup_destination, action.config_path)
            raise SafetyError(
                f"{action.config_path} is not a JSON object after nvidia-ctk; "
                f"{'restored backup' if restored else 'no backup was available'}"
            )
        runtimes = data.get("runtimes")
        if not isinstance(runtimes, dict) or "nvidia" not in runtimes:
            restored = self._restore_if_possible(backup_destination, action.config_path)
            self.logger.log(
                "config_verification_failed",
                component=plan.component,
                status="failed",
                path=action.config_path,
                error="nvidia runtime missing after nvidia-ctk",
                restored=restored,
            )
            raise SafetyError(
                f"{action.config_path} does not contain runtimes.nvidia after nvidia-ctk; "
                f"{'restored backup' if restored else 'no backup was available'}"
            )
        self.logger.log(
            "command_finished",
            component=plan.component,
            status="ok",
            command=action.render,
            returncode=result.returncode,
        )
        records.append(
            ActionRecord(
                description=action.description,
                status="ok",
                command=action.render,
                exit_code=result.returncode,
            )
        )
        return records

    def _restore_if_possible(self, backup: str | None, target: str) -> bool:
        if not backup or not self.fs.exists(backup):
            return False
        return self.fs.copy_file(backup, target)

    def _restore_docker_config(
        self,
        action: RestoreDockerConfigAction,
        plan: InstallationPlan,
        backups: list[str],
    ) -> list[ActionRecord]:
        source_content = self.fs.read_text(action.backup_source)
        if source_content is None:
            raise InstallationError(f"cannot read backup: {action.backup_source}")
        try:
            data = json.loads(source_content)
        except json.JSONDecodeError as exc:
            raise SafetyError(f"backup is not valid JSON: {action.backup_source}") from exc
        if not isinstance(data, dict):
            raise SafetyError(f"backup is not a JSON object: {action.backup_source}")
        records: list[ActionRecord] = []
        if self.fs.exists(action.target_path):
            records.append(self._backup(action.target_path, action.description, plan, backups))
        self.fs.write_text(action.target_path, source_content, mode=0o644)
        self.logger.log(
            "docker_config_restored",
            component=plan.component,
            status="ok",
            source=action.backup_source,
            target=action.target_path,
        )
        records.append(
            ActionRecord(
                description=action.description,
                status="written",
                command=action.render,
            )
        )
        return records

    @staticmethod
    def _render_detail(action: Action) -> str | None:
        if isinstance(action, FileAction):
            preview = [line for line in action.content.splitlines() if line.strip()][:6]
            return " | ".join(preview)
        if isinstance(action, DockerRuntimeConfigureAction):
            return "validate JSON after command; backup before modification"
        if isinstance(action, RestoreDockerConfigAction):
            return "backup must be valid JSON"
        return None


def render_plan_text(plan: InstallationPlan, *, dry_run: bool) -> str:
    lines = [f"{plan.title} ({plan.component})"]
    if plan.already_satisfied and not plan.actions:
        lines.append("  Already satisfied; no changes planned.")
    elif plan.actions:
        for action in plan.actions:
            lines.append(f"  [{'plan' if dry_run else 'run'}] {action.render}")
            detail = PlanExecutor._render_detail(action)
            if detail:
                lines.append(f"         {detail}")
    else:
        lines.append("  No changes planned.")
    for warning in plan.warnings:
        lines.append(f"  note: {warning}")
    return "\n".join(lines)
