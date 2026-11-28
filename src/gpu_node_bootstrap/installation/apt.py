"""Package manager ports and apt implementation."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from gpu_node_bootstrap.discovery.parsing import parse_apt_cache_policy
from gpu_node_bootstrap.installation.plan import CommandAction
from gpu_node_bootstrap.platform.runner import CommandRunner

APT_ENV = {"DEBIAN_FRONTEND": "noninteractive"}
DPKG_ENV = {"LC_ALL": "C", "LANG": "C"}


@runtime_checkable
class PackageManager(Protocol):
    def is_installed(self, package: str) -> bool | None: ...

    def candidate_version(self, package: str) -> str | None: ...


class AptPackageManager:
    """Read-only dpkg/apt queries used for idempotency preflight."""

    def __init__(self, runner: CommandRunner) -> None:
        self.runner = runner

    def is_installed(self, package: str) -> bool | None:
        result = self.runner.run(
            [
                "dpkg-query",
                "-W",
                "-f=${db:Status-Abbrev}",
                package,
            ],
            timeout=10.0,
            env=DPKG_ENV,
        )
        if result.error and "command not found" in result.error:
            return None
        if result.ok:
            return result.stdout.strip().startswith("ii")
        if result.returncode == 1:
            return False
        return None

    def candidate_version(self, package: str) -> str | None:
        result = self.runner.run(
            ["apt-cache", "policy", package],
            timeout=15.0,
            env=DPKG_ENV,
        )
        if not result.ok:
            return None
        return parse_apt_cache_policy(result.stdout)


class NoopPackageManager:
    """Deterministic package manager for tests and embedding."""

    def __init__(
        self,
        installed: set[str] | None = None,
        candidates: dict[str, str] | None = None,
    ) -> None:
        self.installed = set(installed or ())
        self.candidates = dict(candidates or {})

    def is_installed(self, package: str) -> bool:
        return package in self.installed

    def candidate_version(self, package: str) -> str | None:
        return self.candidates.get(package)

    def install(self, package: str) -> None:
        self.installed.add(package)


def missing_packages(pm: PackageManager, packages: list[str]) -> list[str]:
    return [package for package in packages if pm.is_installed(package) is not True]


def all_installed(pm: PackageManager, packages: list[str]) -> bool:
    return all(pm.is_installed(package) is True for package in packages)


def apt_update_action(description: str = "refresh apt package index") -> CommandAction:
    return CommandAction(
        description=description,
        argv=("apt-get", "update"),
        env=APT_ENV,
        timeout=300.0,
    )


def apt_install_action(packages: list[str], description: str, *, recommends: bool = False) -> CommandAction:
    argv = ["apt-get", "install", "--yes"]
    argv.append("--install-recommends" if recommends else "--no-install-recommends")
    argv.extend(packages)
    return CommandAction(
        description=description,
        argv=tuple(argv),
        env=APT_ENV,
        timeout=1800.0,
    )
