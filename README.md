# gpu-node-bootstrap

Discover, validate, configure, and report NVIDIA GPU node readiness for private AI inference.

`gpu-node-bootstrap` is a read-only-first CLI for fresh Ubuntu GPU servers and existing production nodes. It uses the official NVIDIA, Docker, Ubuntu, and DCGM components rather than reimplementing drivers, CUDA, `nvidia-smi`, or telemetry. Every change is planned, logged, backed up where applicable, and requires `--yes`; every check carries evidence and remediation.

[![CI](https://github.com/oasabdul/GPU-Node-Bootstrap/actions/workflows/ci.yml/badge.svg)](https://github.com/oasabdul/GPU-Node-Bootstrap/actions/workflows/ci.yml)

> **Status:** `0.1.0`. Live detection works on Linux and macOS. Installation and configuration are implemented for Ubuntu 22.04/24.04 LTS only. Hardware-independent tests pass on macOS and Linux; NVIDIA hardware and real apt/Docker tests are opt-in.

## Overview

The first repository in the private AI infrastructure collection answers one question: **is this NVIDIA node ready to host inference, and if not, why?**

It discovers hardware and software through injectable command runners, evaluates readiness with explicit evidence, and can plan the documented Ubuntu installation steps for Docker, the NVIDIA Container Toolkit, DCGM, and the DCGM Exporter. It is deliberately conservative:

- It never claims a GPU is inference-ready merely because `nvidia-smi` exists.
- It never guesses CUDA compatibility from a driver version; CUDA is read from the `nvidia-smi` header.
- It never pulls a container image during validation.
- It refuses to replace a working NVIDIA driver automatically.
- It does not modify unrecognised Docker or apt configuration without `--force` and a backup.
- It has no telemetry, no credential handling, and no remote calls except the package downloads explicitly shown in an approved install plan.

## Features

- **Read-only discovery** of OS, kernel, CPU, memory, disks, network interfaces, NVIDIA GPUs, PCI devices, driver, CUDA report, toolkit, Docker, DCGM, and exporter.
- **30 evidence-backed readiness checks** with `ok`, `warning`, `error`, and `unknown` states, required/optional severity, remediation, and measured/derived basis.
- **Check catalogue** via `gpu-bootstrap checks [--json] [--category CATEGORY]`: stable IDs, severity, descriptions, and remediation guidance without probing the host.
- **Graceful hardware absence**: no tracebacks on CPU-only servers or macOS; missing tools become `unknown` or `error` checks.
- **Machine-readable output** with a stable `schema_version` for CI and the deployment kit.
- **Deterministic demo** (`report --demo`) that runs the real validation engine against a fixture, never touching the host.
- **Safe Ubuntu installation planning** for driver, Docker CE, NVIDIA Container Toolkit, DCGM, and the package-based DCGM Exporter.
- **Dry-run by default**; exact commands printed; append-only JSONL installation log; Docker `daemon.json` backup/validate/restore.
- **Idempotency preflight** before package, repository, file, service, and Docker configuration operations.
- **Rollback guidance** via `--print-rollback`, with honest limitations for driver and package removal.
- **Doctor** command for troubleshooting Python, configuration, permissions, hardware visibility, and tool availability.
- **Ansible playbook** and example inventory for fleet use.

## Architecture

```text
cli/            Typer commands, global options, output, exit codes
domain/         Pydantic models, check helper, readiness logic
discovery/      OS, GPU, software, network, storage, container probes and parsers
validation/     checks, engine, doctor
installation/   apt planner/executor, Docker config, toolkit, DCGM, logging, rollback
reporting/      text, JSON, Markdown, demo fixture
platform/       CommandRunner, FileSystem, distro adapters
```

Ports and adapters keep hardware and distro specifics out of validation:

- `CommandRunner` — `SubprocessRunner` in production, fake runners in tests; no direct `subprocess` calls elsewhere.
- `FileSystem` — real and in-memory implementations.
- `PackageManager` — `AptPackageManager` and `NoopPackageManager`.
- `DistroAdapter` — `UbuntuAdapter` plus `GenericDistroAdapter`; new distros register an adapter without editing checks.

See [docs/architecture.md](docs/architecture.md) for the data flow and layering rules.

## Quick Start

The deterministic demo works on any macOS or Linux machine:

```bash
uv venv
uv pip install -e '.[dev]'
uv run gpu-bootstrap report --demo
uv run gpu-bootstrap validate --json || true
```

Live read-only discovery:

```bash
uv run gpu-bootstrap checks --category gpu
uv run gpu-bootstrap detect --json
uv run gpu-bootstrap inspect --section gpu
uv run gpu-bootstrap validate
```

Install/configure preview on a supported Ubuntu node:

```bash
sudo uv run gpu-bootstrap install --component toolkit
sudo uv run gpu-bootstrap configure --component runtime
```

The command is a dry run unless `--yes` is supplied. `--dry-run` forces a preview even if `--yes` is present.

## Installation

Requirements:

- Python 3.11 or newer.
- Linux Ubuntu 22.04/24.04 LTS for install/configure; detection also runs on other Linux and macOS.
- Root (`sudo`) only for apply operations.

From this repository:

```bash
uv venv
uv pip install -e '.[dev]'
uv run gpu-bootstrap version
```

Build and install a wheel:

```bash
uv build
python3 -m pip install dist/gpu_node_bootstrap-0.1.0-py3-none-any.whl
gpu-bootstrap version
```

Do not mix with a system-managed Python on Ubuntu without a virtual environment; use `uv tool install .` or a dedicated venv. See [docs/installation.md](docs/installation.md) for Ansible and uninstall guidance.

## Configuration

The optional YAML configuration follows the collection envelope:

```yaml
apiVersion: pai/v1
kind: GpuBootstrapConfig
metadata:
  name: gpu-01
spec:
  node_id: gpu-01
  thresholds:
    min_free_disk_gb: 50
    min_free_memory_gb: 8
    max_gpu_temperature_c: 85
    max_gpu_memory_used_percent: 95
    disk_mount: /
  install:
    log_file: /var/log/gpu-bootstrap/install.log
    docker_config_file: /etc/docker/daemon.json
  discovery:
    command_timeout_seconds: 10
    container_timeout_seconds: 90
    container_image: null
```

Use `--config FILE` before the command, or set `GPU_BOOTSTRAP_CONFIG_FILE` / `PAI_CONFIG_FILE`. Unknown keys are rejected. `${VAR}` and `${VAR:-default}` interpolation is supported. Precedence is CLI flag > environment variable > file > built-in default.

Validate the configuration without probing the host:

```bash
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml config validate
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml config validate --json
gpu-bootstrap config schema
```

See [docs/configuration.md](docs/configuration.md) and [examples/config/gpu-bootstrap.yaml](examples/config/gpu-bootstrap.yaml).

## Usage

| Command | Purpose |
|---|---|
| `gpu-bootstrap detect [--json] [--output FILE]` | Read-only host/GPU/software discovery. |
| `gpu-bootstrap inspect [--section gpu\|os\|software\|all] [--json]` | Detailed discovery sections. |
| `gpu-bootstrap checks [--json] [--category CATEGORY]` | List validation checks, severity, and remediation without probing. |
| `gpu-bootstrap validate [--json] [--strict] [--container]` | Readiness checks and exit code. |
| `gpu-bootstrap install [--dry-run] [--yes] [--component ...]` | Plan/apply documented Ubuntu packages. |
| `gpu-bootstrap configure [--dry-run] [--yes] [--component ...]` | Plan/apply runtime, DCGM, exporter configuration. |
| `gpu-bootstrap report [--json] [--output FILE] [--demo] [--format text\|json\|markdown]` | Full readiness report. |
| `gpu-bootstrap doctor [--json]` | Tool and environment diagnostics. |
| `gpu-bootstrap version` | Print `gpu-bootstrap 0.1.0`. |
| `gpu-bootstrap config validate\|schema` | Configuration validation / JSON Schema. |

Exit codes:

| Code | Meaning |
|---|---|
| `0` | Command succeeded, or all required checks passed. |
| `1` | A required check failed, or an apply action failed. |
| `2` | Warnings only (or skipped optional components in a mixed install). |
| `3` | Usage or configuration error; apply refused for safety. |
| `4` | Unsupported environment (non-Ubuntu install/configure, missing root, unavailable component). |

Validation distinguishes passed (`ok`), warning (`warning`), failed (`error`), and unverified (`unknown`). `--strict` makes warnings and required unverified checks return `1`. See [docs/usage.md](docs/usage.md) for every flag and example.

Container visibility is checked only when explicitly requested:

```bash
sudo gpu-bootstrap validate --container --json
sudo gpu-bootstrap validate --container --container-image nvidia/cuda:12.4.1-base-ubuntu22.04
```

The image must already exist locally and contain `nvidia-smi`; the probe uses `docker run --pull=never` and never pulls.

## Integration

The stable report file / CLI exit code is the interface consumed by the deployment kit and diagnostics repository. JSON includes:

```json
{
  "schema_version": "1.0",
  "host": "gpu-01",
  "node_id": "gpu-01",
  "overall_status": "ready",
  "checks": [
    {
      "id": "gpu.devices_present",
      "status": "ok",
      "required": true,
      "message": "4 NVIDIA GPU(s) detected: NVIDIA H100 80GB HBM3",
      "remediation": null,
      "evidence": {"count": 4}
    }
  ],
  "summary": {"total": 30, "ok": 30, "warning": 0, "error": 0, "unknown": 0}
}
```

No credential is read, emitted, or stored. Raw command output is excluded unless global `--verbose`/`--debug` is used, and is redacted before entering evidence. See [docs/integration.md](docs/integration.md).

## Testing

```bash
uv run pytest -m "not integration and not gpu" -q
uv run ruff check .
uv run mypy src
```

The default suite (more than 130 tests on the reference environment) runs on macOS and Linux without NVIDIA hardware and without executing apt, Docker, systemctl, or nvidia-ctk changes. Installation tests assert command plans, dry-run safety, idempotency, backup/restore, and append-only logging with fake runners and filesystems. Integration and GPU suites are opt-in and excluded by markers.

Opt-in suites:

```bash
uv run pytest -m integration -q   # disposable Ubuntu host only
uv run pytest -m gpu -q           # real NVIDIA GPU and driver
```

See [docs/testing.md](docs/testing.md) and [docs/troubleshooting.md](docs/troubleshooting.md).

## Troubleshooting

Common results:

- `os.supported` error on macOS/Debian: expected; read-only detection still works, install/configure do not.
- `gpu.nvidia_smi` error: install a supported NVIDIA driver; do not expect this project to replace a working driver.
- `driver.nouveau` error: blacklist nouveau, rebuild initramfs, reboot.
- `docker.daemon` error with permission denied: run with sudo or grant Docker access explicitly.
- `toolkit.configured` error: `sudo nvidia-ctk runtime configure --runtime=docker`, then restart Docker.
- `dcgm.installed` warning: monitoring is optional; install from the official NVIDIA repo.
- `install` returns `4`: no supported Ubuntu distro, no root for apply, or the component package is not available in configured repositories.

Full guidance is in [docs/troubleshooting.md](docs/troubleshooting.md).

## Security

- No plaintext secrets in source, tests, examples, logs, or images.
- The CLI reads no credentials and sends no telemetry.
- Raw output, when enabled with `--verbose`/`--debug`, is redacted for tokens, authorization headers, and sensitive paths.
- Apply mode requires `--yes`; driver installation is explicit and refuses to replace a working driver.
- Docker configuration is backed up before modification, validated as JSON, and restored on command/validation failure.
- Package and repository URLs are official and visible in dry-run output.
- Container validation never pulls images automatically.

Software isolation is not equivalent to physical isolation; driver-level operations and Docker daemon access are privileged. See [SECURITY.md](SECURITY.md) and [docs/security.md](docs/security.md).

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md), run the default test suite, keep command execution injectable, add fixtures for every new parser, and document safety limitations. Do not add real credentials or hardware-dependent tests to the default suite.

## Licence

Apache License 2.0. See [LICENSE](LICENSE).

Copyright 2026 Abdul Rahman.