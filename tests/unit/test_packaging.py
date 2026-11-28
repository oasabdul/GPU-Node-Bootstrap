"""Packaging, version, and required-deliverable checks."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from gpu_node_bootstrap import __version__
from gpu_node_bootstrap.config import load_config
from gpu_node_bootstrap.platform.filesystem import RealFileSystem

ROOT = Path(__file__).parent.parent.parent

REQUIRED_DOCS = {
    "README.md",
    "LICENSE",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "SECURITY.md",
    "docs/installation.md",
    "docs/configuration.md",
    "docs/architecture.md",
    "docs/usage.md",
    "docs/troubleshooting.md",
    "docs/development.md",
    "docs/testing.md",
    "docs/security.md",
}

README_SECTIONS = {
    "## Overview",
    "## Features",
    "## Architecture",
    "## Quick Start",
    "## Installation",
    "## Configuration",
    "## Usage",
    "## Integration",
    "## Testing",
    "## Troubleshooting",
    "## Security",
    "## Contributing",
    "## Licence",
}


def test_version_files_agree():
    version = (ROOT / "VERSION").read_text().strip()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert version == "0.1.0"
    assert project["project"]["version"] == version
    assert __version__ == version
    assert project["project"]["requires-python"] == ">=3.11"


def test_console_script_and_dependencies():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert project["project"]["scripts"]["gpu-bootstrap"] == "gpu_node_bootstrap.cli.main:main"
    dependencies = " ".join(project["project"]["dependencies"]).lower()
    for package in ("typer", "pydantic", "rich", "pyyaml"):
        assert package in dependencies
    assert "pytest" in " ".join(project["project"]["optional-dependencies"]["dev"])


def test_required_repository_files_exist():
    missing = [name for name in REQUIRED_DOCS if not (ROOT / name).exists()]
    assert missing == []
    assert (ROOT / "Makefile").exists()
    assert (ROOT / ".env.example").exists()
    assert (ROOT / ".gitignore").exists()
    assert (ROOT / ".github/workflows/ci.yml").exists()
    assert (ROOT / "deploy/ansible/playbook.yml").exists()
    assert (ROOT / "deploy/ansible/inventory.example.yml").exists()
    assert (ROOT / "examples/demo.sh").exists()
    assert os.access(ROOT / "examples/demo.sh", os.X_OK)


def test_readme_has_required_sections():
    readme = (ROOT / "README.md").read_text()
    missing = [section for section in README_SECTIONS if section not in readme]
    assert missing == []


def test_license_is_apache_2():
    license_text = (ROOT / "LICENSE").read_text()
    assert license_text.startswith("Apache License")
    assert "Version 2.0" in license_text


def test_example_configuration_validates():
    loaded = load_config(str(ROOT / "examples/config/gpu-bootstrap.yaml"), RealFileSystem())
    assert loaded.config.spec.node_id == "gpu-01"
    assert loaded.config.apiVersion == "pai/v1"


def test_ci_matrix_and_checks():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    for version in ('"3.11"', '"3.12"', '"3.13"'):
        assert version in ci
    assert "ruff check ." in ci
    assert "pytest -m" in ci
    assert "uv build" in ci


def test_env_example_has_no_obvious_secret_values():
    text = (ROOT / ".env.example").read_text()
    for marker in ("sk-", "hf_", "ghp_", "AKIA"):
        assert marker not in text
