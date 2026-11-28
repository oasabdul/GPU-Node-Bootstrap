# Usage

All examples assume `gpu-bootstrap` is installed and on `PATH`. From a source
checkout use `uv run gpu-bootstrap ...` with the same arguments.

Global options must appear **before** the command:

```bash
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml --verbose validate
gpu-bootstrap --debug detect --json
```

| Option | Meaning |
|---|---|
| `--config FILE`, `-c FILE` | YAML configuration path. |
| `--verbose`, `-v` | Include redacted raw command output in check evidence. |
| `--debug` | Debug logs plus verbose evidence. |
| `--help` | Command help. |

## `detect`

```bash
gpu-bootstrap detect
gpu-bootstrap detect --json
gpu-bootstrap detect --json --output /var/lib/gpu-bootstrap/detect.json
```

Read-only discovery. Exit `0` on success even when no GPU is present; the JSON
shows `gpus: []` and probe failures. `--output` writes the JSON file and also
prints the selected output to stdout. Discovery never changes the host.

## `inspect`

```bash
gpu-bootstrap inspect --section gpu
gpu-bootstrap inspect --section os --json
gpu-bootstrap inspect --section software --json
gpu-bootstrap inspect --section all --json
```

Sections are `gpu`, `os`, `software`, and `all`. An invalid section exits `3`.
JSON sections include `schema_version`, `section`, host identity, and the
requested payload; `all` returns the full `DiscoveryResult`.

## `checks`

```bash
gpu-bootstrap checks
gpu-bootstrap checks --json
gpu-bootstrap checks --category gpu
gpu-bootstrap checks --json --category docker
```

Lists the validation registry without discovering the host or loading
configuration thresholds. IDs are stable, and every entry includes its
category, `required`/`optional` severity, a short description, and remediation
guidance. Checks are ordered by category, then ID. `--category` is
case-insensitive; an unknown category exits `3` and prints the valid categories.

JSON output includes `schema_version`, the normalized `category` (or `null`),
`total`, and a `checks` array:

```json
{
  "schema_version": "1.0",
  "category": "gpu",
  "total": 7,
  "checks": [
    {
      "id": "gpu.devices_present",
      "category": "gpu",
      "required": true,
      "severity": "required",
      "condition": null,
      "description": "At least one NVIDIA GPU is visible to nvidia-smi.",
      "remediation": "Confirm physical GPUs, power, PCI enumeration, and driver binding. ..."
    }
  ]
}
```

`condition` explains checks whose required severity depends on context, such as
Docker being installed or `--container` being requested.

## `validate`

```bash
gpu-bootstrap validate
gpu-bootstrap validate --json
gpu-bootstrap validate --strict
gpu-bootstrap validate --json --container
gpu-bootstrap validate --json --container --container-image nvidia/cuda:12.4.1-base-ubuntu22.04
gpu-bootstrap validate --min-free-disk-gb 100 --min-free-memory-gb 16
```

Runs the 30 checks. Exit codes:

| Result | Exit |
|---|---|
| ready | `0` |
| degraded | `2` |
| unknown | `2` |
| not_ready | `1` |
| usage/configuration | `3` |
| unsupported environment | `4` on commands that cannot operate; validation itself reports unsupported OS as a required `error` → `1` |

`--strict` makes warnings and required unverified checks return `1`. Check
statuses use `ok`, `warning`, `error`, `unknown`; human output labels them
`PASS`, `WARN`, `FAIL`, `UNVERIFIED`.

Threshold flags override environment and configuration. `--container-image`
requires `--container`. The probe:

- selects a local NVIDIA CUDA image by default, or validates the supplied image
  is local;
- never pulls (`--pull=never`);
- runs `nvidia-smi -L` with `--gpus all`;
- returns `unknown` when no local image is available or GPU access is
  inconclusive, and `error` on a clear GPU/runtime failure.

## `install`

```bash
gpu-bootstrap install
gpu-bootstrap install --component toolkit
gpu-bootstrap install --component driver
gpu-bootstrap install --component docker --dry-run
sudo gpu-bootstrap install --component toolkit --yes
sudo gpu-bootstrap install --yes --log-file /var/log/gpu-bootstrap/install.log
sudo gpu-bootstrap install --component driver --print-rollback
```

Components:

| Component | Default set | Operations |
|---|---|---|
| `driver` | no | Refuses if a driver is loaded; otherwise queries `ubuntu-drivers devices` and plans `ubuntu-drivers install`. |
| `docker` | yes | Official Docker apt repository/key; Docker CE packages; enable/start Docker. Refuses `docker.io` conflict. |
| `toolkit` | yes | Official NVIDIA Container Toolkit repo/key; documented toolkit package set. |
| `dcgm` | yes | `datacenter-gpu-manager-4-cuda<major>` for the CUDA major reported by `nvidia-smi`; requires NVIDIA CUDA repo and an apt candidate. |
| `monitoring` | yes | Documented `datacenter-gpu-manager-exporter` package; requires DCGM. |

Safety behavior:

- Without `--yes`, the command is a dry run even if `--dry-run` is omitted.
- `--dry-run` forces a preview even with `--yes`.
- Apply requires root; otherwise exit `4`.
- Every plan is idempotent and prints exact commands.
- Unrecognised apt/`daemon.json` config is refused without `--force`; backups are
  still created with `--force`.
- Failure stops the plan; log status is appended.
- Explicit unsupported component exits `4` with an official link. In the
  default multi-component mode, unsupported optional components are reported
  and the command exits `2`.
- `--print-rollback` prints inverse guidance and executes nothing.
- `--no-restart` omits the Docker restart; run
  `sudo systemctl restart docker` manually.

Logs default to `/var/log/gpu-bootstrap/install.log` and are JSON Lines,
append-only. If the default path is unwritable in a dry run, the log is marked
unavailable without failing; apply refuses before changes if its log cannot be
opened.

## `configure`

```bash
gpu-bootstrap configure
gpu-bootstrap configure --component runtime --dry-run
sudo gpu-bootstrap configure --component runtime --yes
sudo gpu-bootstrap configure --component runtime --yes --no-restart
sudo gpu-bootstrap configure --component dcgm --yes
sudo gpu-bootstrap configure --component monitoring --yes
sudo gpu-bootstrap configure --component runtime \
  --restore-docker-config /etc/docker/daemon.json.gpu-bootstrap.20261128T000000Z.bak \
  --yes
```

Components:

| Component | Operations |
|---|---|
| `runtime` | Backs up `daemon.json`, runs `nvidia-ctk runtime configure --runtime=docker`, validates JSON, restores on failure, optionally restarts Docker. |
| `dcgm` | Enables/starts `nvidia-dcgm`; component must be installed. |
| `monitoring` | Enables/starts `nvidia-dcgm-exporter`; package must be installed. |

`--restore-docker-config` validates the supplied backup as a JSON object, backs
up the current target, restores it atomically, and optionally restarts Docker.
It is only valid with the `runtime` component (or no component, which selects
runtime for restore). Invalid backups are rejected.

`--print-rollback` prints safe guidance. The runtime rollback points at the
timestamped backup and the built-in restore path.

## `report`

```bash
gpu-bootstrap report
gpu-bootstrap report --json
gpu-bootstrap report --format markdown
gpu-bootstrap report --json --output /var/lib/gpu-bootstrap/readiness.json
gpu-bootstrap report --demo
gpu-bootstrap report --demo --json
```

- Default: human text report.
- `--json`: stable readiness JSON with `schema_version`, `mode`, system, GPU,
  software, checks, summary.
- `--format markdown`: human/Markdown table report.
- `--output FILE`: also write the selected format to a file. The content is still
  printed to stdout.
- `--demo`: run the real validation engine against the deterministic four-H100
  fixture without touching the host. `mode` is `demo`; do not treat it as live
  evidence. The demo ignores live config and uses built-in thresholds.
- The report command returns `0` when it successfully renders, even if the
  overall status is `not_ready`. Use `validate` for gating.

JSON is intended for CI, the deployment kit, and diagnostics. Text/Markdown are
for humans. `--json` cannot be combined with `--format markdown`.

## `doctor`

```bash
gpu-bootstrap doctor
gpu-bootstrap doctor --json
```

Checks Python, package import, configuration validity, platform support,
root privileges, log-path writability, `nvidia-smi`, GPU visibility, Docker
daemon, toolkit, and DCGM. Missing hardware is a warning, not a traceback.
Invalid configuration is a required error (`1`); otherwise warnings produce `2`.
It is a diagnostic command, not a readiness gate.

## `version`

```bash
gpu-bootstrap version
# gpu-bootstrap 0.1.0
```

## `config validate` and `config schema`

```bash
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml config validate
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml config validate --json
gpu-bootstrap config schema
gpu-bootstrap config schema --output /etc/gpu-bootstrap/schema.json
```

`config validate` produces valid/invalid output and exits `3` for invalid
configuration. It does not probe the host. `config schema` emits the JSON Schema
generated from the Pydantic model.

## Exit codes

| Code | Contract |
|---|---|
| `0` | Success; validation ready; no required failures. |
| `1` | Required check failed; validate strict warning; apply action failed. |
| `2` | Warnings only, unknown/unverified, or skipped optional components. |
| `3` | Usage or configuration error; safety refusal; invalid command option. |
| `4` | Unsupported environment (distro, platform, missing root/required component). |

Usage errors are intentionally remapped from Typer/Click's default `2` to `3`.

## Logging and raw output

- CLI machine output goes to stdout.
- Logs go to stderr; JSON logging is enabled with `PAI_LOG_FORMAT=json`.
- `PAI_LOG_LEVEL` accepts `debug`, `info`, `warning`, `error`.
- Raw probe output is only placed into evidence with global `--verbose` or
  `--debug`; it is redacted first. Do not enable verbose mode when command output
  might contain sensitive paths in an untrusted environment.
- The installation log is separate and append-only; inspect it with `jq`.

## Examples

Gate a deployment:

```bash
if gpu-bootstrap validate --strict --json > readiness.json; then
  echo "node ready"
else
  code=$?
  echo "node not ready (exit $code)"
  jq '.checks[] | select(.status != "ok")' readiness.json
fi
```

Generate a report for an artifact store:

```bash
gpu-bootstrap report --json --output "/var/lib/gpu-bootstrap/readiness-$(hostname).json"
```

Preview a complete installation without root:

```bash
gpu-bootstrap install --dry-run --log-file /tmp/gpu-bootstrap-preview.log
```