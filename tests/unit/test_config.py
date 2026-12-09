"""Configuration loading, interpolation, and precedence tests."""

from __future__ import annotations

import pytest

from gpu_node_bootstrap.config import (
    ConfigurationError,
    default_config,
    load_config,
    with_threshold_overrides,
)
from tests.support import FakeFileSystem, fixture


def _fs_with(name: str, path: str = "/etc/gpu-bootstrap/config.yaml") -> FakeFileSystem:
    return FakeFileSystem(files={path: fixture(name)})


def test_builtin_defaults_when_default_file_missing():
    loaded = load_config(None, FakeFileSystem(), env={})
    assert loaded.source == "default"
    assert loaded.path is None
    assert loaded.config.spec.thresholds.min_free_disk_gb == 50
    assert loaded.config.apiVersion == "pai/v1"


def test_valid_yaml_is_loaded():
    fs = _fs_with("config_valid.yaml")
    loaded = load_config("/etc/gpu-bootstrap/config.yaml", fs, env={})
    assert loaded.source == "file"
    assert loaded.config.metadata.name == "gpu-01"
    assert loaded.config.spec.node_id == "gpu-01"
    assert loaded.config.spec.thresholds.min_free_disk_gb == 100
    assert loaded.config.spec.discovery.container_image.endswith("ubuntu22.04")


def test_unknown_keys_are_rejected():
    fs = _fs_with("config_unknown_key.yaml")
    with pytest.raises(ConfigurationError, match="unknown_key"):
        load_config("/etc/gpu-bootstrap/config.yaml", fs, env={})


def test_wrong_kind_is_rejected():
    fs = _fs_with("config_wrong_kind.yaml")
    with pytest.raises(ConfigurationError, match="kind"):
        load_config("/etc/gpu-bootstrap/config.yaml", fs, env={})


def test_explicit_missing_path_is_rejected():
    with pytest.raises(ConfigurationError, match="missing file"):
        load_config("/missing.yaml", FakeFileSystem(), env={})


def test_environment_path_missing_is_rejected():
    with pytest.raises(ConfigurationError, match="missing file"):
        load_config(None, FakeFileSystem(), env={"GPU_BOOTSTRAP_CONFIG_FILE": "/nope.yaml"})


def test_environment_interpolation_and_defaults():
    fs = _fs_with("config_interpolated.yaml")
    loaded = load_config(
        "/etc/gpu-bootstrap/config.yaml",
        fs,
        env={"TEST_NODE_ID": "gpu-42", "TEST_DISK_GB": "125"},
    )
    assert loaded.config.spec.node_id == "gpu-42"
    assert loaded.config.spec.thresholds.min_free_disk_gb == 125
    assert loaded.config.spec.install.log_file == "/tmp/gpu-bootstrap/install.log"


def test_missing_interpolation_without_default_is_rejected():
    fs = _fs_with("config_interpolated.yaml")
    with pytest.raises(ConfigurationError, match="TEST_NODE_ID"):
        load_config("/etc/gpu-bootstrap/config.yaml", fs, env={})


def test_environment_override_beats_file():
    fs = _fs_with("config_valid.yaml")
    loaded = load_config(
        "/etc/gpu-bootstrap/config.yaml",
        fs,
        env={
            "GPU_BOOTSTRAP_NODE_ID": "gpu-env",
            "GPU_BOOTSTRAP_MIN_FREE_DISK_GB": "140",
            "GPU_BOOTSTRAP_MAX_GPU_TEMPERATURE_C": "78",
        },
    )
    assert loaded.config.spec.node_id == "gpu-env"
    assert loaded.config.spec.thresholds.min_free_disk_gb == 140
    assert loaded.config.spec.thresholds.max_gpu_temperature_c == 78
    assert "GPU_BOOTSTRAP_NODE_ID" in loaded.env_overrides


def test_invalid_environment_float_is_rejected():
    with pytest.raises(ConfigurationError, match="must be a number"):
        load_config(
            None,
            FakeFileSystem(),
            env={"GPU_BOOTSTRAP_MIN_FREE_DISK_GB": "many"},
        )


def test_invalid_node_id_is_rejected():
    with pytest.raises(ConfigurationError, match="GPU_BOOTSTRAP_NODE_ID"):
        load_config(
            None,
            FakeFileSystem(),
            env={"GPU_BOOTSTRAP_NODE_ID": "bad node id!"},
        )


def test_cli_threshold_overrides_beat_environment():
    config = default_config()
    config.spec.thresholds.min_free_disk_gb = 80
    overridden = with_threshold_overrides(
        config,
        min_free_disk_gb=10,
        min_free_memory_gb=2,
        max_gpu_temperature_c=70,
    )
    assert overridden.spec.thresholds.min_free_disk_gb == 10
    assert overridden.spec.thresholds.min_free_memory_gb == 2
    assert overridden.spec.thresholds.max_gpu_temperature_c == 70
    # Original object is not mutated.
    assert config.spec.thresholds.min_free_disk_gb == 80


def test_invalid_threshold_override_is_rejected():
    with pytest.raises(ConfigurationError, match="threshold"):
        with_threshold_overrides(default_config(), min_free_disk_gb=-1)


def test_empty_yaml_file_is_rejected():
    fs = FakeFileSystem(files={"/etc/gpu-bootstrap/config.yaml": "\n"})
    with pytest.raises(ConfigurationError, match="empty"):
        load_config("/etc/gpu-bootstrap/config.yaml", fs, env={})


def test_non_mapping_yaml_is_rejected():
    fs = FakeFileSystem(files={"/etc/gpu-bootstrap/config.yaml": "- a\n- b\n"})
    with pytest.raises(ConfigurationError, match="mapping"):
        load_config("/etc/gpu-bootstrap/config.yaml", fs, env={})


def test_configuration_path_that_is_a_directory_is_rejected():
    fs = FakeFileSystem(directories={"/etc/gpu-bootstrap/config.yaml"})
    with pytest.raises(ConfigurationError, match="not a regular file"):
        load_config("/etc/gpu-bootstrap/config.yaml", fs, env={})
