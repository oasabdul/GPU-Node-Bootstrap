# Architecture

## Design constraints

1. **Read-only by default.** Discovery, validation, reporting, demo, and doctor
   never change the host.
2. **Upstream-first.** Drivers, CUDA, `nvidia-smi`, DCGM, Docker, and the
   NVIDIA Container Toolkit are used as installed; none are reimplemented.
3. **Ports and adapters.** Commands, filesystem, packages, and distro policy are
   injected. Validation does not know Ubuntu specifics.
4. **Evidence, not guesses.** Every passing check carries evidence. CUDA is read
   from `nvidia-smi`; it is never inferred from a driver version. Missing data
   becomes `unknown`.
5. **Plans before changes.** Every mutation is an explicit action. Dry-run prints
   the exact command or file operation; apply requires `--yes` and root.
6. **Fail closed.** Invalid configuration is rejected, unknown Docker/apt config
   requires `--force` plus a backup, and a failed runtime configuration restores
   the previous `daemon.json`.

## Layering

```text
cli/
  main.py            Typer commands, exit codes, output routing
  runtime.py         Real services, loaded config, clock, node identity

domain/
  models.py          Pydantic public JSON models + internal inventory
  readiness.py       check construction, summary, overall status, exit codes

discovery/
  collector.py       one read-only orchestration pass
  system.py          uname, os-release, lscpu, meminfo, df, interfaces
  gpu.py             nvidia-smi query/header/list/topology, lspci, procfs
  software.py        driver, CUDA report, toolkit, Docker, DCGM, exporter
  driver_state.py    dpkg, lsmod/nouveau, DKMS, /dev/nvidia*
  container.py       explicit, local-only container GPU probe
  parsing.py         pure parsers with fixture-backed tests
  probes.py          probe IDs, timeouts, raw output retention

validation/
  checks.py          30 check implementations and severity
  engine.py          context, report construction
  doctor.py          environment diagnostics

installation/
  apt.py             PackageManager protocol + apt/dpkg implementation
  plan.py            actions, plan, safe executor, backups
  components.py      idempotent planners for each component
  logger.py          append-only JSONL installation log
  orchestrator.py    selection, safety gates, multi-component execution

reporting/
  text.py            human report, validation, inspect, doctor
  json_report.py     stable JSON serialization
  markdown.py        Markdown report
  demo.py            deterministic four-H100 fixture

platform/
  runner.py          CommandRunner + SubprocessRunner (no shell)
  filesystem.py      FileSystem + RealFileSystem, atomic writes/backups
  distro.py          os-release parsing, Ubuntu/Generic adapters
```

Dependencies point downward. `validation` imports domain and discovery models,
never CLI or Typer. `installation` imports platform and domain, never CLI.
Reporting is pure formatting over models.

## Discovery flow

```text
CommandRunner + FileSystem + Configuration
        │
        ├── system probe ── uname, /etc/os-release, lscpu, meminfo, df, ip
        ├── GPU probe ───── nvidia-smi query/header/-L/topo, lspci, procfs
        ├── container ───── only if explicitly requested; local image only
        ├── software ────── nvidia-smi, driver, CUDA, toolkit, Docker, DCGM
        └── driver state ── dpkg, lsmod/nouveau, DKMS, device nodes
        │
        ▼
DiscoveryData (internal) ──► DiscoveryResult (public detect/inspect JSON)
        │
        ▼
Validation engine ──► ReadinessReport (JSON / text / Markdown)
```

All command execution goes through `ProbeLog.run`, which records an ID, command,
exit code, status, and summary. Raw output is retained only internally and only
serialized into evidence when the global `--verbose`/`--debug` flag is set,
after redaction. There are no direct `subprocess` calls outside
`platform/runner.py`.

Missing binaries, permission errors, timeouts, and malformed output are
normalized into probes and checks. None of these produce a traceback.

## Public models

`detect --json` returns `DiscoveryResult`:

- `schema_version`, `generated_at`, `host`, `node_id`, `node_id_source`;
- `system`: OS, distro, version, kernel, architecture, CPU, memory, disks,
  interfaces, supported flag;
- `gpus`: index, name, UUID, PCI bus ID, memory, utilization, temperature,
  power, driver, compute capability, architecture, topology, MIG devices;
- `software`: driver, CUDA report, toolkit, Docker, Docker NVIDIA runtime,
  nvidia-smi, DCGM, DCGM exporter, container GPU access;
- `probes`: probe IDs and summaries (no raw output).

`validate --json` and `report --json` return `ReadinessReport`, the same report
plus `mode`, `overall_status`, `checks`, and `summary`. `report --json` is the
integration interface; `validate --json` is convenient for CI.

`CheckResult`:

```json
{
  "id": "gpu.cuda_reported",
  "category": "cuda",
  "status": "ok",
  "message": "nvidia-smi reports CUDA compatibility with CUDA 12.8",
  "remediation": null,
  "evidence": {"cuda_version": "12.8", "source": "nvidia-smi header"},
  "measured": true,
  "basis": "measured",
  "required": true
}
```

`basis` distinguishes `measured`, `derived` (a judgement from measurements), and
`estimated` (currently unused; this project presents no estimates). `measured`
is retained for compatibility and is true exactly when the basis is measured in
normal check construction.

## Readiness semantics

Status vocabulary follows the collection convention:

- `ok` — check passed with evidence;
- `warning` — degraded but usable;
- `error` — check failed;
- `unknown` — insufficient information.

Overall status:

| Condition | Overall |
|---|---|
| any required `error` | `not_ready` |
| any required `warning` | `degraded` |
| any required `unknown` | `unknown` |
| only optional warnings/errors | `degraded` |
| all required `ok` | `ready` |
| no required checks | `unknown` |

Exit codes: ready `0`, degraded/unknown `2`, not_ready `1`, usage/config `3`,
unsupported environment `4`. `--strict` maps degraded/unknown to `1`. Required
checks are marked per implementation; optional DCGM/monitoring and topology
checks do not block a ready verdict.

## Installation model

Planners run read-only package and file queries and return an
`InstallationPlan` containing ordered actions:

- `CommandAction` — exact argv and environment;
- `FileAction` — atomic write, optional backup;
- `BackupAction` — timestamped copy;
- `DockerRuntimeConfigureAction` — backup, run `nvidia-ctk`, validate JSON,
  restore on failure;
- `RestoreDockerConfigAction` — validate a backup and atomically restore.

`PlanExecutor` renders every action for dry-run and executes sequentially on
apply. It stops at the first failure, appends to the installation log, records
statuses, and surfaces backup paths. It never runs a shell.

### Idempotency

Before planning, each component checks current state:

- dpkg package status for Docker, toolkit, DCGM, exporter;
- apt candidate availability for DCGM/exporter;
- existing keyring and apt source content;
- systemd enabled/active state;
- `runtimes.nvidia` in `daemon.json`;
- append-only log availability.

An already-satisfied component produces an empty plan.

### Safety gates

- `--yes` is required to leave dry-run; `--dry-run` always wins.
- Root is required for apply.
- Unsupported distro is exit `4`.
- Driver installation is never included in the default component set and never
  replaces a loaded driver.
- Invalid Docker JSON is refused without `--force`; `--force` still creates a
  backup first.
- Docker restart is planned only when configuration changed and `--no-restart`
  is absent; `--yes` is the confirmation.

### Logging and rollback

Installation logs are append-only JSONL at the configured path, with timestamp,
service, version, event, component, command/action, status, return code, and
backup paths. Dry runs may log plans; apply fails before changes if the log
cannot be written. Rollback is guidance only: the tool prints inverse commands
where feasible and clearly states that driver/package rollback is not automated.

## Distro extension

`DistroAdapter` exposes `info`, `official_links`, `support()`,
`apt_architecture()`, and `is_debian_family`. `adapter_for` selects the adapter.
New distros add an adapter and (if install is desired) a package manager; checks
read `support()` and supported architectures without importing distro modules.
Unsupported decisions include official remediation.

## Failure behavior

- A failed probe is an `error`/`unknown` check, not an exception.
- Parse errors are attached to the originating probe.
- Usage errors exit `3`; Click/Typer's default `2` is intentionally remapped for
  the documented contract.
- Unsupported install/configure runs exit `4` before planning.
- Apply command failures return `1` and include the failed command; the runtime
  configurator attempts restore before exiting.
- No secrets are logged; verbose raw output is redacted.