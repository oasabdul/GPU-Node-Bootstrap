# Frequently asked questions

## Scope and safety

### Does `gpu-node-bootstrap` install or replace NVIDIA drivers automatically?

No. The default `install` components are Docker, the NVIDIA Container Toolkit,
DCGM, and the DCGM Exporter. The driver component is explicit:
`gpu-bootstrap install --component driver --yes`. It queries
`ubuntu-drivers devices` and refuses to replace a driver that is already loaded.
Driver selection remains an operator decision.

### Can I run it on a production node?

Yes, for the read-only commands: `checks`, `detect`, `inspect`, `validate`,
`report`, `doctor`, `version`, and `config validate|schema`. Those commands never
change host state. `install` and `configure` are dry runs unless `--yes` is
supplied, and applying changes also requires root.

### Does it send telemetry or read credentials?

No. The tool reads no credentials, stores no secrets, and sends no telemetry.
Discovery output may contain hostnames and hardware identifiers, so treat JSON
reports as operational data when sharing them.

### Does discovery require network access?

No. Discovery runs local commands only. `install --yes` uses apt and the official
package repositories shown in its dry-run plan. Container validation runs
`docker run --pull=never` and never downloads an image.

## Compatibility

### Which operating systems are supported?

Ubuntu 22.04 and 24.04 LTS are supported for `install` and `configure`. Read-only
detection and validation also run on other Linux distributions and macOS, but
the `os.supported` check reports an error because package operations are not
implemented for them.

### Why is `validate` not ready on a CPU-only machine?

`gpu.nvidia_smi` and `gpu.devices_present` are required checks. A machine with no
NVIDIA GPU or driver cannot satisfy them, so the result is `not_ready` and the
exit code is `1`. This is expected. Use `report --demo` to exercise the rendering
and validation paths without hardware.

### Does it support ARM64 GPU servers?

The architecture check accepts `x86_64` and `aarch64`. Package availability still
depends on the official repositories for the specific Ubuntu release. If a
component is unavailable, `install` exits `4` rather than inventing a package or
repository.

### Can I use it with Python 3.10?

No. The package requires Python 3.11 or newer. Python 3.11, 3.12, and 3.13 are
tested in CI.

## Configuration

### Why is my option ignored?

Global options must appear before the command:

```bash
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml validate
```

`gpu-bootstrap validate --config ...` is rejected because `--config` belongs to
the top-level command. Command-specific flags such as `--strict`,
`--container`, and threshold overrides follow the command.

### What is the configuration precedence?

CLI flag > environment variable > YAML file > built-in default. Supported
environment variables are documented in [configuration.md](configuration.md).
Run `gpu-bootstrap config schema` for the complete JSON Schema.

### Why does an unknown YAML key fail validation?

The configuration is strict on purpose. A misspelled threshold or install path
should fail loudly rather than silently fall back to a default that could affect
a production check. Remove the key or add it to the model and documentation.

### Can I keep secrets in the configuration file?

Do not. The configuration model has no credential fields and environment
interpolation is for paths, node IDs, and thresholds. Keep secrets in the
operator's existing secret manager, not in `gpu-bootstrap` YAML or logs.

## Validation results

### What is the difference between `warning`, `error`, and `unknown`?

- `ok`: the evidence satisfies the check.
- `warning`: a real but non-blocking problem, such as an optional component
  missing.
- `error`: the check failed and may block readiness.
- `unknown`: the tool could not obtain trustworthy evidence. Unknown is never
  treated as success.

`--strict` makes warnings and required unverified checks return exit code `1`.
Optional monitoring warnings still produce exit code `2` without `--strict`.

### Why exit code `2` when the report says degraded?

Exit `2` means warnings only. It is a successful run with non-blocking findings,
which lets CI distinguish it from a required failure (`1`) and a usage error
(`3`). See the full table in [usage.md](usage.md).

### Why is the container check `unknown`?

The image must already exist locally and contain `nvidia-smi`. The probe never
pulls an image. Build or pull the image deliberately first, then run:

```bash
gpu-bootstrap validate --container \
  --container-image nvidia/cuda:12.4.1-base-ubuntu22.04 --json
```

Without `--container`, `container.gpu_access` is not applicable and does not
block readiness.

### `nvidia-smi` works but CUDA is still unknown?

CUDA comes only from the `nvidia-smi` header. The tool does not infer CUDA
compatibility from a driver version. Inspect `nvidia-smi` directly; a partial or
broken driver installation can omit the header. See
[troubleshooting.md](troubleshooting.md) for the CUDA check evidence and
remediation.

## Docker and installation

### Docker says permission denied for `/var/run/docker.sock`

The current user lacks Docker daemon access. Run privileged commands with
`sudo`, or have an administrator grant access through the organisation's normal
group policy. The tool does not modify group membership.

### Can I undo `configure --component runtime`?

Yes, if the change created a backup. Backups are siblings of `daemon.json` named
`daemon.json.gpu-bootstrap.YYYYMMDDTHHMMSSZ.bak`. Restore one explicitly:

```bash
sudo gpu-bootstrap configure --component runtime \
  --restore-docker-config /etc/docker/daemon.json.gpu-bootstrap.20261128T000000Z.bak \
  --yes
```

The restore path validates the backup before replacing the live file. Review
[troubleshooting.md](troubleshooting.md) before editing Docker configuration by
hand.

### Why did `install` exit `4`?

Typical causes are an unsupported distro, apply mode without root, or a package
that is not available in the configured official repository. Exit `4` means the
requested environment or component is unsupported; it is not a failed package
command. Run the dry-run plan to see the exact package and repository.

### Can I preview changes without root?

Yes. Dry-run planning is the default and does not require root. Apply mode
requires root and `--yes`. `--print-rollback` also executes nothing.

## Development and integration

### How do I consume the output from CI?

Use `--json` and key on `schema_version` plus `overall_status`, or on the process
exit code. Avoid parsing human-readable text. See
[integration.md](integration.md) for the stable fields and an example.

### Why do some tests require special markers?

The default suite is hardware-free and must not execute apt, Docker, systemctl,
or host-changing commands. Tests marked `integration` need a disposable Ubuntu
host; tests marked `gpu` need real NVIDIA hardware. Run the default suite with:

```bash
uv run pytest -m "not integration and not gpu" -q
```

### How do I add a new check or distro?

Follow [CONTRIBUTING.md](../CONTRIBUTING.md): add fixtures and pure parsers, keep
host access behind the injectable ports, include evidence and remediation, and
update [checks.md](checks.md) or the distro documentation.
