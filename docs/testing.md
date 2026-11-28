# Testing

## Default suite

The default suite must run on macOS and Linux developer machines without an
NVIDIA GPU, Docker, systemd, apt, or root. It must never execute a real
host-changing command.

```bash
uv venv
uv pip install -e '.[dev]'
uv run ruff check .
uv run mypy src
uv run pytest -m "not integration and not gpu" -q
```

Current expected shape: 131 passed, 3 deselected (2 integration + 1 GPU) on the
reference macOS environment. Exact counts can change as tests are added.

## Markers

| Marker | Meaning | Default |
|---|---|---|
| `integration` | Requires a disposable Ubuntu host/container and may run apt, Docker, or systemd. | excluded |
| `gpu` | Requires a real NVIDIA GPU and driver. | excluded |

Run opt-in suites deliberately:

```bash
uv run pytest -m integration -q
uv run pytest -m gpu -q
```

Integration tests must document prerequisites and must not run against a
developer's production machine. The repository's integration file intentionally
skips unless `GPU_BOOTSTRAP_ALLOW_SYSTEM_TESTS=1` is set and remains a scaffold
for a disposable environment; it does not mutate the current host.

GPU tests use the real `SubprocessRunner` and `RealFileSystem` only in
`tests/gpu/`. They skip if `nvidia-smi` is absent.

## Fixtures

`tests/fixtures/` contains realistic output for every parsed command or file:

- `nvidia-smi` query CSV, full header, `-L`, `topo -m`, version;
- `lspci -D`;
- `/proc/driver/nvidia/version` and GPU information;
- Ubuntu 22.04/24.04 and Debian 12 `os-release`;
- `lscpu`, `/proc/meminfo`, `df -B1`, macOS `df -k`, `ip -j addr`, `ifconfig`;
- Docker info JSON/text, Docker version JSON/text, image list;
- NVIDIA Container Toolkit and container CLI output;
- DCGM version/discovery, exporter output, systemd activity;
- dpkg package state, DKMS status, lsmod;
- Ubuntu `ubuntu-drivers devices`, apt policy;
- Docker daemon JSON: normal, already configured, invalid;
- configuration YAML: valid, unknown key, wrong kind, interpolation;
- malformed NVIDIA CSV and permission-denied stderr.

Tests use realistic command keys and assert parser behavior, not host state.

## Test doubles

`tests/support.py` provides:

- `FakeRunner`: exact argv → `CommandResult`, missing-command behavior,
  `which`, call recording, optional side effects.
- `FakeFileSystem`: in-memory files/directories, atomic-write recording,
  append, copy, glob, access.
- `build_full_host()`: four H100s, Ubuntu 24.04, toolkit, Docker with NVIDIA
  runtime, DCGM, exporter, DKMS, device nodes.
- `build_no_gpu_host()`: Ubuntu without NVIDIA.
- `build_macos_host()`: Darwin fallback paths.
- `make_runtime()`: fixed clock and identity for CLI tests.

The full-host fixture is used by discovery, validation, reporting, installation,
and CLI tests. No real commands run when these doubles are injected.

## Installation tests

Tests assert:

- dry-run makes no configuration writes and executes no mutating commands;
- exact planned command sequences for Docker, toolkit, DCGM, and exporter;
- dpkg/systemd idempotency: installed components produce empty plans;
- refusal without `--yes` and without root;
- unsupported distro/component exits;
- unrecognised apt source / invalid daemon JSON refusal and `--force` behavior;
- Docker config backup, JSON validation, restore on command failure, and
  explicit backup restore;
- append-only JSONL installation log event shape;
- rollback print-only behavior;
- default all-component dry-run includes Docker, toolkit, DCGM, monitoring and
  surfaces unsupported as exit `2` warnings.

## CLI tests

`typer.testing.CliRunner` exercises:

- version, help, usage exit codes (3 for bad command/option);
- detect JSON and output file, inspect sections;
- validate ready/failed/strict/degraded/container/verbose;
- report demo text/JSON/Markdown/conflict/output;
- doctor degraded and invalid config;
- config validate/schema;
- install/configure dry-run, unsupported platform, rollback, idempotency.

CLI tests monkeypatch `gpu_node_bootstrap.cli.main.create_runtime` to inject the
fixture runtime; no host command is executed.

## Snapshots

`tests/snapshots/` holds deterministic demo outputs:

- `demo_report.txt`
- `demo_validation.txt`
- `demo_report.md`
- `demo_report.json`

The demo timestamp is fixed (`2026-11-28T00:00:00Z`) and the host is `gpu-01`.
Snapshots catch accidental JSON schema, text layout, and Markdown changes.
Regenerate them only after reviewing the diff (see
[development.md](development.md)).

## Coverage

```bash
make coverage
# or
uv run pytest -m "not integration and not gpu" --cov=gpu_node_bootstrap --cov-report=term-missing
```

Coverage is a signal, not a target. Safety-critical paths (refusal, backup,
restore, dry-run) must be tested explicitly.

## CI

`.github/workflows/ci.yml` runs on Python 3.11, 3.12, and 3.13:

- `ruff check .`
- `mypy src`
- default pytest selection
- `uv build`
- deterministic demo
- artifact upload

No CI job requires NVIDIA hardware, root, apt writes, Docker, or network access
beyond package installation.

## Hardware test prerequisites

For `tests/gpu/`:

- Ubuntu 22.04/24.04 or compatible Linux;
- NVIDIA GPU visible to `nvidia-smi`;
- loaded driver;
- no need for Docker, DCGM, or toolkit for the basic visibility test;
- do not run on a production host during active inference.

The GPU test is read-only. Real installation tests belong in a disposable VM or
container, not on hardware shared with workloads.

## Debugging test failures

- Missing/contradictory probes: inspect `DiscoveryData.probes` and the raw map in
  the fake runtime.
- Validation changes: check required flags and optional warnings; a healthy node
  should remain `ready` with optional unknowns.
- Installation: assert planned actions and `FakeRunner.calls`; remember that
  planning performs read-only `which`, dpkg, and systemctl probes.
- CLI: ensure monkeypatch targets `gpu_node_bootstrap.cli.main`, not the package
  attribute, and inject a runtime before invoking `app`.
- Snapshot diffs: regenerate only after confirming the output change is intended.