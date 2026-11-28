"""Injectable command execution primitives.

No discovery, validation, or installation code calls ``subprocess`` directly.
Every command goes through a :class:`CommandRunner`, which makes the complete
probe surface testable with fixtures.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

DEFAULT_TIMEOUT_SECONDS = 10.0
_MISSING_EXIT = 127
_TIMEOUT_EXIT = 124
_DENIED_EXIT = 126


@dataclass(frozen=True)
class CommandResult:
    """Result of one command invocation, including failures to execute."""

    argv: tuple[str, ...]
    returncode: int
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0
    error: str | None = None
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None and self.returncode == 0

    @property
    def command_text(self) -> str:
        return shlex.join(self.argv)

    def combined_output(self) -> str:
        if self.stdout and self.stderr:
            return f"{self.stdout.rstrip()}\n{self.stderr.rstrip()}"
        return (self.stdout or self.stderr).rstrip()

    def failure_summary(self, limit: int = 300) -> str:
        text = self.error or (self.stderr.strip() or self.stdout.strip() or f"exit code {self.returncode}")
        text = " ".join(text.split())
        if len(text) > limit:
            text = text[: limit - 3] + "..."
        return text


@runtime_checkable
class CommandRunner(Protocol):
    """Read-only command execution port used across the package."""

    def run(
        self,
        argv: Sequence[str],
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
        cwd: str | None = None,
    ) -> CommandResult:
        """Run a command without a shell and never raise for normal failures."""
        ...

    def which(self, program: str) -> str | None:
        """Resolve an executable on PATH."""
        ...


class SubprocessRunner:
    """Production runner built on :mod:`subprocess` (never a shell)."""

    def run(
        self,
        argv: Sequence[str],
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
        cwd: str | None = None,
    ) -> CommandResult:
        args = tuple(str(part) for part in argv)
        if not args:
            raise ValueError("argv must not be empty")
        merged_env = os.environ.copy()
        if env:
            merged_env.update({str(k): str(v) for k, v in env.items()})
        started = time.monotonic()
        try:
            completed = subprocess.run(
                list(args),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=merged_env,
                cwd=cwd,
                check=False,
                stdin=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            return CommandResult(
                argv=args,
                returncode=_MISSING_EXIT,
                error=f"command not found: {args[0]}",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except PermissionError as exc:
            return CommandResult(
                argv=args,
                returncode=_DENIED_EXIT,
                error=f"permission denied executing {args[0]}: {exc}",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except subprocess.TimeoutExpired as exc:
            stdout = _decode_exc(exc.stdout)
            stderr = _decode_exc(exc.stderr)
            return CommandResult(
                argv=args,
                returncode=_TIMEOUT_EXIT,
                stdout=stdout,
                stderr=stderr,
                error=f"timed out after {timeout:g}s",
                timed_out=True,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except OSError as exc:
            return CommandResult(
                argv=args,
                returncode=_MISSING_EXIT,
                error=f"failed to execute {args[0]}: {exc}",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        return CommandResult(
            argv=args,
            returncode=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def which(self, program: str) -> str | None:
        return shutil.which(program)


def _decode_exc(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def render_command(argv: Sequence[str], env: Mapping[str, str] | None = None) -> str:
    """Render a command for dry-run output, including significant env vars."""

    prefix = ""
    if env:
        prefix = " ".join(f"{key}={shlex.quote(value)}" for key, value in sorted(env.items()))
        if prefix:
            prefix += " "
    return prefix + shlex.join(str(part) for part in argv)
