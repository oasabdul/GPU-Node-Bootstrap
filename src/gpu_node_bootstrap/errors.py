"""Domain exceptions and process exit codes."""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    """Documented CLI exit codes."""

    OK = 0
    FAILED = 1
    WARNING = 2
    USAGE = 3
    UNSUPPORTED = 4


class GpuBootstrapError(Exception):
    """Base class for expected, user-facing errors."""

    exit_code: int = int(ExitCode.USAGE)


class ConfigurationError(GpuBootstrapError):
    """Configuration file or option value is invalid."""

    exit_code = int(ExitCode.USAGE)


class UsageError(GpuBootstrapError):
    """Invalid command usage discovered after argument parsing."""

    exit_code = int(ExitCode.USAGE)


class SafetyError(GpuBootstrapError):
    """A destructive operation was refused for safety."""

    exit_code = int(ExitCode.USAGE)


class UnsupportedEnvironmentError(GpuBootstrapError):
    """The host cannot execute the requested operation."""

    exit_code = int(ExitCode.UNSUPPORTED)


class InstallationError(GpuBootstrapError):
    """A planned installation action failed."""

    exit_code = int(ExitCode.FAILED)


class ComponentUnsupportedError(GpuBootstrapError):
    """The requested component is not available on this environment."""

    exit_code = int(ExitCode.UNSUPPORTED)

    def __init__(self, component: str, message: str, remediation: str | None = None) -> None:
        super().__init__(message)
        self.component = component
        self.remediation = remediation


class CommandFailedError(InstallationError):
    """A command in an installation plan returned a non-zero status."""

    def __init__(self, action: str, result_command: str, message: str) -> None:
        super().__init__(f"{action} failed ({result_command}): {message}")
        self.action = action
        self.result_command = result_command
