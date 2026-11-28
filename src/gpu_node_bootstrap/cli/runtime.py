"""Runtime services and dependency construction for the CLI."""

from __future__ import annotations

import os
import socket
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from gpu_node_bootstrap.config import (
    GpuBootstrapConfig,
    LoadedConfig,
    default_config,
    load_config,
)
from gpu_node_bootstrap.discovery import collect_discovery
from gpu_node_bootstrap.domain.models import DiscoveryData, NodeIdSource
from gpu_node_bootstrap.platform.distro import (
    DistroAdapter,
    DistroInfo,
    adapter_for,
)
from gpu_node_bootstrap.platform.filesystem import FileSystem, RealFileSystem
from gpu_node_bootstrap.platform.runner import CommandRunner, SubprocessRunner


@dataclass(frozen=True)
class CliOptions:
    config_path: str | None = None
    verbose: bool = False
    debug: bool = False


@dataclass
class Runtime:
    runner: CommandRunner
    fs: FileSystem
    loaded: LoadedConfig
    hostname: str
    is_root: bool
    verbose: bool = False
    debug: bool = False
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    @property
    def config(self) -> GpuBootstrapConfig:
        return self.loaded.config

    def with_config(self, config: GpuBootstrapConfig) -> Runtime:
        return replace(self, loaded=replace(self.loaded, config=config))

    def discover(
        self,
        *,
        container_requested: bool = False,
        container_image: str | None = None,
    ) -> DiscoveryData:
        return collect_discovery(
            self.runner,
            self.fs,
            self.config,
            container_requested=container_requested,
            container_image=container_image,
            now=self.clock(),
            hostname=self.hostname,
        )

    def node_identity(self, hostname: str | None = None) -> tuple[str, NodeIdSource]:
        configured = self.config.spec.node_id
        if configured:
            return configured, "config"
        return hostname or self.hostname, "hostname"

    def adapter(self, data: DiscoveryData) -> DistroAdapter:
        distro = DistroInfo(
            id=data.system.distro,
            name=(
                data.system.distro.title()
                if data.system.distro and data.system.distro != "unknown"
                else (data.system.os.title() or "Unknown")
            ),
            version_id=data.system.version,
            codename=data.system.codename,
            arch=data.system.architecture or "unknown",
        )
        return adapter_for(distro)


def _is_root() -> bool:
    geteuid = getattr(os, "geteuid", None)
    return bool(geteuid and geteuid() == 0)


def create_runtime(options: CliOptions) -> Runtime:
    fs = RealFileSystem()
    loaded = load_config(options.config_path, fs)
    return Runtime(
        runner=SubprocessRunner(),
        fs=fs,
        loaded=loaded,
        hostname=socket.gethostname(),
        is_root=_is_root(),
        verbose=options.verbose or options.debug,
        debug=options.debug,
    )


def create_default_runtime(options: CliOptions) -> Runtime:
    """Runtime used by doctor when the configured file cannot be loaded."""

    return Runtime(
        runner=SubprocessRunner(),
        fs=RealFileSystem(),
        loaded=LoadedConfig(config=default_config(), path=None, source="default", env_overrides=[]),
        hostname=socket.gethostname(),
        is_root=_is_root(),
        verbose=options.verbose or options.debug,
        debug=options.debug,
    )


def options_from_context(ctx_object: object | None) -> CliOptions:
    if isinstance(ctx_object, CliOptions):
        return ctx_object
    return CliOptions()
