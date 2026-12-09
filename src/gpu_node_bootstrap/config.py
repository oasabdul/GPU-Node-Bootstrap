"""Configuration loading, environment interpolation, and validation.

Human-authored configuration is YAML with the collection envelope. Unknown
keys are rejected. Precedence is CLI flag > environment variable > file >
built-in default.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from gpu_node_bootstrap.errors import ConfigurationError
from gpu_node_bootstrap.platform.filesystem import FileSystem

DEFAULT_CONFIG_PATH = "/etc/gpu-bootstrap/config.yaml"
CONFIG_PATH_ENV_VARS = ("GPU_BOOTSTRAP_CONFIG_FILE", "PAI_CONFIG_FILE")
_INTERPOLATION = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
_NODE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Metadata(StrictModel):
    name: str = "default"


class Thresholds(StrictModel):
    min_free_disk_gb: float = Field(default=50.0, gt=0)
    min_free_memory_gb: float = Field(default=8.0, gt=0)
    max_gpu_temperature_c: float = Field(default=85.0, gt=0, le=150)
    max_gpu_memory_used_percent: float = Field(default=95.0, gt=0, le=100)
    disk_mount: str = "/"

    @property
    def min_free_disk_bytes(self) -> int:
        return int(self.min_free_disk_gb * 1024**3)

    @property
    def min_free_memory_bytes(self) -> int:
        return int(self.min_free_memory_gb * 1024**3)


class InstallConfig(StrictModel):
    log_file: str = "/var/log/gpu-bootstrap/install.log"
    docker_config_file: str = "/etc/docker/daemon.json"
    docker_keyring_file: str = "/etc/apt/keyrings/docker.asc"
    docker_source_file: str = "/etc/apt/sources.list.d/docker.list"
    toolkit_keyring_file: str = "/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg"
    toolkit_source_file: str = "/etc/apt/sources.list.d/nvidia-container-toolkit.list"
    driver_tool: str = "ubuntu-drivers"
    dcgm_exporter_package: str = "datacenter-gpu-manager-exporter"
    restart_docker: bool = True


class DiscoveryConfig(StrictModel):
    command_timeout_seconds: float = Field(default=10.0, gt=0)
    container_timeout_seconds: float = Field(default=90.0, gt=0)
    container_image: str | None = None


class Spec(StrictModel):
    node_id: str | None = None
    thresholds: Thresholds = Field(default_factory=Thresholds)
    install: InstallConfig = Field(default_factory=InstallConfig)
    discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)

    @field_validator("node_id")
    @classmethod
    def _valid_node_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not _NODE_ID.match(value):
            raise ValueError(
                "node_id must be 1-63 characters of letters, digits, '.', '_' or '-' "
                "and must start with a letter or digit"
            )
        return value


class GpuBootstrapConfig(StrictModel):
    apiVersion: Literal["pai/v1"] = "pai/v1"
    kind: Literal["GpuBootstrapConfig"] = "GpuBootstrapConfig"
    metadata: Metadata = Field(default_factory=Metadata)
    spec: Spec = Field(default_factory=Spec)


@dataclass(frozen=True)
class LoadedConfig:
    config: GpuBootstrapConfig
    path: str | None
    source: Literal["default", "file"]
    env_overrides: list[str] = field(default_factory=list)

    def describe(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "source": self.source,
            "apiVersion": self.config.apiVersion,
            "kind": self.config.kind,
            "name": self.config.metadata.name,
            "node_id": self.config.spec.node_id,
            "env_overrides": list(self.env_overrides),
        }


def resolve_config_path(explicit_path: str | None, env: dict[str, str]) -> tuple[str | None, bool]:
    """Return (path, required). Explicit/configured paths must exist."""

    if explicit_path:
        return os.path.expanduser(explicit_path), True
    for name in CONFIG_PATH_ENV_VARS:
        value = env.get(name)
        if value:
            return os.path.expanduser(value), True
    return DEFAULT_CONFIG_PATH, False


def interpolate(value: Any, env: dict[str, str], trail: str = "config") -> Any:
    if isinstance(value, dict):
        return {key: interpolate(item, env, f"{trail}.{key}") for key, item in value.items()}
    if isinstance(value, list):
        return [interpolate(item, env, f"{trail}[]") for item in value]
    if isinstance(value, str):

        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            default = match.group(2)
            if name in env:
                return env[name]
            if default is not None:
                return default
            raise ConfigurationError(f"{trail}: environment variable ${{{name}}} is not set and has no default")

        return _INTERPOLATION.sub(replace, value)
    return value


def parse_env_float(env: dict[str, str], name: str) -> float | None:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return None
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number, got {raw!r}") from exc


def apply_environment_overrides(
    config: GpuBootstrapConfig, env: dict[str, str]
) -> tuple[GpuBootstrapConfig, list[str]]:
    clone = config.model_copy(deep=True)
    overrides: list[str] = []

    if value := env.get("GPU_BOOTSTRAP_NODE_ID"):
        try:
            clone.spec.node_id = Spec(node_id=value).node_id
        except ValidationError as exc:
            raise ConfigurationError(f"GPU_BOOTSTRAP_NODE_ID is invalid: {exc}") from exc
        overrides.append("GPU_BOOTSTRAP_NODE_ID")

    env_float_fields = {
        "GPU_BOOTSTRAP_MIN_FREE_DISK_GB": "min_free_disk_gb",
        "GPU_BOOTSTRAP_MIN_FREE_MEMORY_GB": "min_free_memory_gb",
        "GPU_BOOTSTRAP_MAX_GPU_TEMPERATURE_C": "max_gpu_temperature_c",
        "GPU_BOOTSTRAP_MAX_GPU_MEMORY_USED_PERCENT": "max_gpu_memory_used_percent",
    }
    for env_name, field_name in env_float_fields.items():
        parsed = parse_env_float(env, env_name)
        if parsed is not None:
            setattr(clone.spec.thresholds, field_name, parsed)
            overrides.append(env_name)

    text_fields = {
        "GPU_BOOTSTRAP_LOG_FILE": ("install", "log_file"),
        "GPU_BOOTSTRAP_DOCKER_CONFIG": ("install", "docker_config_file"),
        "GPU_BOOTSTRAP_CONTAINER_IMAGE": ("discovery", "container_image"),
        "GPU_BOOTSTRAP_DCGM_EXPORTER_PACKAGE": ("install", "dcgm_exporter_package"),
    }
    for env_name, (section, attr) in text_fields.items():
        if value := env.get(env_name):
            setattr(getattr(clone.spec, section), attr, value)
            overrides.append(env_name)

    try:
        clone = GpuBootstrapConfig.model_validate(clone.model_dump())
    except ValidationError as exc:
        raise ConfigurationError(f"environment overrides produced invalid config: {exc}") from exc
    return clone, overrides


def load_config(
    explicit_path: str | None,
    fs: FileSystem,
    env: dict[str, str] | None = None,
) -> LoadedConfig:
    environment = dict(os.environ if env is None else env)
    path, required = resolve_config_path(explicit_path, environment)
    raw_text: str | None = None
    source: Literal["default", "file"]
    if path and fs.exists(path):
        if not fs.is_file(path):
            raise ConfigurationError(f"configuration path is not a regular file: {path}")
        raw_text = fs.read_text(path)
        if raw_text is None:
            raise ConfigurationError(f"cannot read configuration file: {path}")
    elif required:
        label = (explicit_path and "--config") or "configuration environment variable"
        raise ConfigurationError(f"{label} points to a missing file: {path}")

    if raw_text is None:
        config = GpuBootstrapConfig()
        source = "default"
        used_path: str | None = None
    else:
        try:
            data = yaml.safe_load(raw_text)
        except yaml.YAMLError as exc:
            raise ConfigurationError(f"invalid YAML in {path}: {exc}") from exc
        if data is None:
            raise ConfigurationError(f"configuration file is empty: {path}")
        if not isinstance(data, dict):
            raise ConfigurationError(f"configuration root must be a mapping: {path}")
        data = interpolate(data, environment)
        try:
            config = GpuBootstrapConfig.model_validate(data)
        except ValidationError as exc:
            raise ConfigurationError(f"invalid configuration in {path}:\n{exc}") from exc
        source = "file"
        used_path = path

    config, overrides = apply_environment_overrides(config, environment)
    return LoadedConfig(
        config=config,
        path=used_path,
        source=source,
        env_overrides=overrides,
    )


def with_threshold_overrides(
    config: GpuBootstrapConfig,
    *,
    min_free_disk_gb: float | None = None,
    min_free_memory_gb: float | None = None,
    max_gpu_temperature_c: float | None = None,
) -> GpuBootstrapConfig:
    """Apply CLI threshold flags over environment/file configuration."""

    if all(value is None for value in (min_free_disk_gb, min_free_memory_gb, max_gpu_temperature_c)):
        return config
    clone = config.model_copy(deep=True)
    if min_free_disk_gb is not None:
        clone.spec.thresholds.min_free_disk_gb = min_free_disk_gb
    if min_free_memory_gb is not None:
        clone.spec.thresholds.min_free_memory_gb = min_free_memory_gb
    if max_gpu_temperature_c is not None:
        clone.spec.thresholds.max_gpu_temperature_c = max_gpu_temperature_c
    try:
        return GpuBootstrapConfig.model_validate(clone.model_dump())
    except ValidationError as exc:
        raise ConfigurationError(f"invalid threshold override: {exc}") from exc


def config_schema() -> dict[str, Any]:
    return GpuBootstrapConfig.model_json_schema()


def default_config() -> GpuBootstrapConfig:
    return GpuBootstrapConfig()


def display_path(path: str | None) -> str:
    return path or "(built-in defaults)"


__all__ = [
    "DEFAULT_CONFIG_PATH",
    "GpuBootstrapConfig",
    "LoadedConfig",
    "apply_environment_overrides",
    "config_schema",
    "default_config",
    "interpolate",
    "load_config",
    "resolve_config_path",
]
