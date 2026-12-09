# Roadmap

This roadmap describes direction, not a release promise. Priorities can change
after field reports from real GPU nodes. Safety and evidence quality come before
new installation features.

## Guiding constraints

- Read-only commands must stay read-only and hardware-independent tests must
  stay offline.
- A check may report `unknown`; it must never guess `ok`.
- Installation changes must remain explicit, idempotent, dry-run first, and
  recoverable.
- JSON output is an integration contract. Breaking changes require a
  `schema_version` change and a migration note.

## Near term

### 1. Broaden real-hardware evidence

- Add fixtures and parser tests for more `nvidia-smi`, DCGM, Docker, and
  `nvidia-ctk` versions, especially error and partial-output cases.
- Validate the check catalogue against additional GPU generations, driver
  branches, and container toolkit releases.
- Document which conclusions are measured, derived, or unavailable for each
  check.

### 2. Harden installation and recovery paths

- Add more failure-injection tests around apt repository setup, Docker restart,
  and `daemon.json` restore.
- Improve rollback guidance for package downgrades and partially applied
  component sets without claiming unsupported automatic removal.
- Review package and repository handling against current official NVIDIA,
  Docker, and Ubuntu documentation before widening support.

### 3. Distribution support

- Evaluate a Debian 12 adapter and a conservative non-Ubuntu read-only profile.
- Keep unsupported distributions explicit: no package operations without a
  tested adapter and documented repositories.
- Document architecture-specific caveats for ARM64 servers.

### 4. Reporting and integration ergonomics

- Publish a stable JSON Schema reference for the readiness report alongside the
  existing configuration schema.
- Add examples for consuming exit codes and `overall_status` from CI without
  parsing human-readable output.
- Improve redaction coverage tests for verbose evidence and installation logs.

### 5. Developer experience

- Raise coverage of CLI error paths, parser branches, and installation refusal
  paths without weakening the offline default suite.
- Keep `ruff`, `mypy`, pre-commit hooks, and the Python test matrix current.
- Document reproducible local reproduction steps for bug reports.

## Later or exploratory

These items need design work and should not be treated as scheduled:

- A read-only fleet summary that aggregates existing JSON reports without
  contacting nodes.
- Pluggable package-manager adapters beyond apt, only with official repository
  documentation and disposable-host tests.
- Richer topology and NUMA evidence for multi-GPU inference placement.
- Optional export of a compact readiness artifact for deployment tooling.

## Non-goals

- Reimplementing NVIDIA drivers, CUDA, `nvidia-smi`, Docker, or DCGM.
- Silently installing or replacing a working driver.
- Pulling container images during validation or reporting.
- Reading credentials, storing secrets, or sending telemetry.
- Claiming physical isolation from software sandboxing.
- Supporting every Linux distribution without a tested adapter and documented
  package path.

## How to influence the roadmap

Open a feature request with the GPU node workflow, current workaround, safety
impact, and authoritative documentation for any new package or repository. See
[CONTRIBUTING.md](../CONTRIBUTING.md) and the
[feature request template](../.github/ISSUE_TEMPLATE/feature_request.yml).
