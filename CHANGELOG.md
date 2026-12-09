# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `gpu-bootstrap checks [--json] [--category CATEGORY]` lists the validation
  check catalogue with stable IDs, categories, required/optional severity,
  descriptions, and remediation guidance without probing the host. Output is
  deterministic and an unknown category exits `3`.

### Tests

- Cover the CLI output-write failure path so an unwritable `--output` location
  exits `3` with an actionable error instead of a traceback.

### Fixed

- Reject a configuration path that exists but is a directory with a clear
  "not a regular file" error instead of a generic read failure.

## [0.1.0] - 2026-11-28

### Added

- `gpu-bootstrap` CLI with `detect`, `inspect`, `validate`, `install`,
  `configure`, `report`, `doctor`, `version`, and `config validate|schema`.
- Evidence-backed readiness model with 30 checks across OS, GPU, driver, CUDA,
  permissions, toolkit, Docker, DCGM, storage, network, and container access.
- Injectable `CommandRunner` and `FileSystem` ports with fixture-backed parsers
  for `nvidia-smi`, `lspci`, procfs, `/etc/os-release`, Docker, DCGM, DKMS,
  dpkg, `ip`, `df`, and related command output.
- Deterministic `report --demo` fixture for four NVIDIA H100 GPUs on Ubuntu
  24.04, with text, JSON, and Markdown renderers.
- Safe Ubuntu 22.04/24.04 installation planning for the NVIDIA driver, Docker
  CE, NVIDIA Container Toolkit, DCGM, and the documented DCGM Exporter package.
- Docker runtime configuration through `nvidia-ctk`, with automatic
  `daemon.json` backup, JSON validation, restore on failure, and an explicit
  `--restore-docker-config` path.
- Idempotent apt, repository, service, and file operations; exact dry-run
  command output; append-only JSONL installation log.
- `--print-rollback` guidance with explicit driver/package limitations.
- `doctor` diagnostics for Python, configuration, privileges, log path,
  hardware visibility, Docker, toolkit, and DCGM.
- Ansible playbook and inventory example.
- CI for Python 3.11, 3.12, and 3.13: lint, type check, tests, package build,
  and demo execution.

### Security

- No credential reading, storage, or telemetry.
- Raw output is excluded unless explicitly enabled and is redacted before
  entering evidence.
- Apply mode requires `--yes`; destructive actions are refused without it.
- Container validation never pulls images.

[Unreleased]: https://github.com/oasabdul/GPU-Node-Bootstrap/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/oasabdul/GPU-Node-Bootstrap/releases/tag/v0.1.0