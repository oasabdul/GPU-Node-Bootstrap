"""Probe bookkeeping around the injectable command runner."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from gpu_node_bootstrap.domain.models import ProbeInfo
from gpu_node_bootstrap.logging_utils import get_logger
from gpu_node_bootstrap.platform.runner import (
    CommandResult,
    CommandRunner,
    render_command,
)

_log = get_logger("probes")


@dataclass
class ProbeLog:
    """Records every command and keeps raw output out of public JSON."""

    records: list[ProbeInfo] = field(default_factory=list)
    raw_outputs: dict[str, str] = field(default_factory=dict)

    def run(
        self,
        runner: CommandRunner,
        probe_id: str,
        argv: Sequence[str],
        *,
        timeout: float = 10.0,
        env: Mapping[str, str] | None = None,
        missing_status: str = "error",
    ) -> CommandResult:
        result = runner.run(argv, timeout=timeout, env=env)
        if result.ok:
            status = "ok"
            message = "exit 0"
        elif result.error and "command not found" in result.error:
            status = missing_status
            message = result.error
        elif result.timed_out:
            status = "error"
            message = result.error or "timed out"
        else:
            status = "error"
            message = f"exit {result.returncode}: {result.failure_summary(limit=180)}"
        self.records.append(
            ProbeInfo(
                id=probe_id,
                command=render_command(argv),
                status=status,  # type: ignore[arg-type]
                message=message,
                exit_code=result.returncode,
            )
        )
        if result.stdout or result.stderr:
            self.raw_outputs[probe_id] = result.combined_output()
        _log.debug(
            "probe complete",
            extra={
                "probe": probe_id,
                "command": render_command(argv),
                "exit_code": result.returncode,
                "probe_status": status,
            },
        )
        return result

    def note(
        self,
        probe_id: str,
        *,
        status: str,
        message: str,
        command: str = "(internal)",
        exit_code: int | None = None,
    ) -> None:
        self.records.append(
            ProbeInfo(
                id=probe_id,
                command=command,
                status=status,  # type: ignore[arg-type]
                message=message,
                exit_code=exit_code,
            )
        )

    def parse_failure(self, probe_id: str, message: str) -> None:
        """Mark the originating command as failed, not as two contradictory probes."""

        for record in reversed(self.records):
            if record.id == probe_id:
                record.status = "error"
                record.message = f"parse failed: {message}"
                return
        self.note(
            probe_id,
            status="error",
            message=f"parse failed: {message}",
            command="(parsed output)",
        )
