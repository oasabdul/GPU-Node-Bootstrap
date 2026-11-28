# Configuration

Human-authored configuration is YAML with the collection envelope. Machine
output is JSON. The schema is defined by the Pydantic models in
`src/gpu_node_bootstrap/config.py`; unknown keys are rejected.

## File discovery and precedence

Configuration path resolution:

1. `--config FILE` (must appear before the command);
2. `GPU_BOOTSTRAP_CONFIG_FILE`;
3. `PAI_CONFIG_FILE`;
4. `/etc/gpu-bootstrap/config.yaml`;
5. built-in defaults when no path exists.

A path explicitly supplied by CLI or environment must exist; a missing default
path silently uses built-ins.

Value precedence:

```text
CLI flag > environment variable > YAML file > built-in default
```

`GPU_BOOTSTRAP_*` variables override their corresponding file values. CLI
threshold flags on `validate` override both.

## Envelope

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
    docker_keyring_file: /etc/apt/keyrings/docker.asc
    docker_source_file: /etc/apt/sources.list.d/docker.list
    toolkit_keyring_file: /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
    toolkit_source_file: /etc/apt/sources.list.d/nvidia-container-toolkit.list
    driver_tool: ubuntu-drivers
    dcgm_exporter_package: datacenter-gpu-manager-exporter
    restart_docker: true
  discovery:
    command_timeout_seconds: 10
    container_timeout_seconds: 90
    container_image: null
```

`apiVersion` must be `pai/v1`; `kind` must be `GpuBootstrapConfig`. The metadata
name is descriptive. Comments are allowed; unknown keys at any level are
rejected during validation.

## Fields

### `spec.node_id`

Stable node identity used in reports and intended for accounting integrations.
If unset, the hostname is used for display and `node_id_source` is
`"hostname"`. A configured value sets `node_id_source` to `"config"`.

Validation: 1–63 characters of letters, digits, `.`, `_`, or `-`, starting with a
letter or digit. The hostname fallback is never treated as an accounting
identity.

Environment: `GPU_BOOTSTRAP_NODE_ID`.

### `spec.thresholds`

| Key | Default | Meaning | Environment |
|---|---|---|---|
| `min_free_disk_gb` | `50` | Required free space on `disk_mount`; below it is an error. | `GPU_BOOTSTRAP_MIN_FREE_DISK_GB` |
| `min_free_memory_gb` | `8` | Free host memory warning threshold. | `GPU_BOOTSTRAP_MIN_FREE_MEMORY_GB` |
| `max_gpu_temperature_c` | `85` | Temperature warning threshold. | `GPU_BOOTSTRAP_MAX_GPU_TEMPERATURE_C` |
| `max_gpu_memory_used_percent` | `95` | Already-used GPU memory warning threshold. | `GPU_BOOTSTRAP_MAX_GPU_MEMORY_USED_PERCENT` |
| `disk_mount` | `/` | Mount point checked for disk space. | — |

CLI overrides on `validate`:

```bash
gpu-bootstrap validate --min-free-disk-gb 100 \
  --min-free-memory-gb 16 --max-gpu-temperature-c 80
```

Values must be positive; temperature is limited to 150 °C and memory percentage
to 100.

### `spec.install`

| Key | Default | Meaning |
|---|---|---|
| `log_file` | `/var/log/gpu-bootstrap/install.log` | Append-only JSONL installation log. |
| `docker_config_file` | `/etc/docker/daemon.json` | Docker daemon config; backed up before runtime changes. |
| `docker_keyring_file` | `/etc/apt/keyrings/docker.asc` | Official Docker signing key path. |
| `docker_source_file` | `/etc/apt/sources.list.d/docker.list` | Docker apt source file. |
| `toolkit_keyring_file` | `/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg` | NVIDIA toolkit signing keyring. |
| `toolkit_source_file` | `/etc/apt/sources.list.d/nvidia-container-toolkit.list` | Toolkit apt source file. |
| `driver_tool` | `ubuntu-drivers` | Ubuntu's documented driver selector. |
| `dcgm_exporter_package` | `datacenter-gpu-manager-exporter` | Documented DCGM Exporter package. |
| `restart_docker` | `true` | Whether `configure runtime` plans a Docker restart. |

Environment: `GPU_BOOTSTRAP_LOG_FILE`, `GPU_BOOTSTRAP_DOCKER_CONFIG`,
`GPU_BOOTSTRAP_DCGM_EXPORTER_PACKAGE`.

Paths and package names are configurable so operators can adapt to a documented
upstream change, but they are not a license to invent names. Unsupported
components are reported with official remediation links.

### `spec.discovery`

| Key | Default | Meaning |
|---|---|---|
| `command_timeout_seconds` | `10` | Per-command timeout for discovery probes. |
| `container_timeout_seconds` | `90` | Timeout for the explicit container GPU probe. |
| `container_image` | `null` | Local image used by `validate --container`; never pulled. |

Environment: `GPU_BOOTSTRAP_CONTAINER_IMAGE`.

If no image is configured, the container probe selects a locally present NVIDIA
CUDA image; if none exists, the result is `unknown` with a remediation to pass
`--container-image`. The probe uses `docker run --pull=never`.

## Environment interpolation

Strings may reference `${VAR}` or `${VAR:-default}`:

```yaml
spec:
  node_id: ${NODE_ID:-gpu-01}
  install:
    log_file: ${GPU_BOOTSTRAP_LOG_FILE:-/var/log/gpu-bootstrap/install.log}
```

- Missing variable without default: configuration error (exit `3`).
- Missing variable with default: default is used.
- Interpolation runs after YAML parsing, before model validation.
- Interpolated secrets are never logged; avoid secrets in config anyway.

## Secrets

This tool reads no credentials and has no upstream API keys. Never commit tokens,
private keys, or passwords in YAML. If a future extension needs a secret, use an
environment variable from a protected environment or a secrets manager, not a
plaintext YAML value. `.env.example` includes only safe placeholders.

## Validate and schema

```bash
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml config validate
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml config validate --json
gpu-bootstrap config schema
gpu-bootstrap config schema --output /etc/gpu-bootstrap/schema.json
```

Exit `0` means valid; exit `3` means a usage or configuration error. Invalid
JSON/YAML output is non-sensitive and includes the failing field.

Configuration errors are raised before host discovery for commands that load
the file. `doctor` reports an invalid configuration as a failed required check
instead of aborting, so it remains useful for repair.

## Complete example

[examples/config/gpu-bootstrap.yaml](../examples/config/gpu-bootstrap.yaml)
is validated in CI. The demo intentionally uses built-in defaults and ignores a
live host configuration so `report --demo` is deterministic.