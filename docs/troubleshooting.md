# Troubleshooting

Start with:

```bash
gpu-bootstrap doctor
gpu-bootstrap detect --json > /tmp/detect.json
gpu-bootstrap validate --json > /tmp/validate.json || true
jq '.checks[] | select(.status != "ok")' /tmp/validate.json
```

Logs go to stderr. Add `PAI_LOG_LEVEL=debug` for command-level probe summaries
(never credentials), or `gpu-bootstrap --verbose validate` for redacted raw
output in evidence.

## Exit codes

| Code | Likely cause |
|---|---|
| `1` | A required check failed or an apply action failed. Read `checks[].status`. |
| `2` | Warnings only, unknown/unverified, or optional components skipped. Use `--strict` to make warnings fatal. |
| `3` | Bad option/section/component, invalid config, missing `--yes` for direct apply, unreadable output path, safety refusal. |
| `4` | Not Ubuntu 22.04/24.04, platform unsupported for install/configure, apply without root, or component package unavailable. |

## Check-specific results

### `os.supported` error

Only Ubuntu 22.04/24.04 LTS is supported for install/configure. Debian, Ubuntu
non-LTS, and macOS produce an error here. Read-only detection still works on
other Linux and macOS. Do not force package operations on an unsupported
distro; add an adapter or use the documented installation manually.

### `os.architecture` error

Supported architectures are x86_64 and aarch64. Other architectures require an
explicit port. `uname -m` and `/etc/os-release` are the evidence.

### `gpu.nvidia_smi` error / `gpu.devices_present` error

Confirm hardware and driver visibility:

```bash
lspci -D | grep -i nvidia
nvidia-smi -L
nvidia-smi -q | head -30
lsmod | grep -E 'nvidia|nouveau'
```

If `nvidia-smi` is missing, install the driver managed by your organisation. Do
not expect this tool to replace a working driver automatically; the `driver`
component only plans Ubuntu's recommended installation when no driver is loaded.

If `lspci` sees more NVIDIA GPU controllers than `nvidia-smi`, check driver
binding, `dmesg`, PCIe power, and IOMMU. `gpu.pci_visibility` warns about this.

### `gpu.driver_loaded` error

The driver version is read from `/proc/driver/nvidia/version` or the
`nvidia-smi` header. If both are missing, the kernel module is not loaded. Check:

```bash
cat /proc/driver/nvidia/version
modinfo nvidia
dmesg | grep -i nvidia | tail -50
```

Reboot if the module was just rebuilt. Do not edit `/dev/nvidia*` permissions by
hand; use the driver/package mechanism.

### `gpu.cuda_reported` warning or unknown

This check only accepts a CUDA version printed in the `nvidia-smi` header. The
tool never infers CUDA compatibility from the driver version. If the header is
missing, inspect:

```bash
nvidia-smi
```

A broken/partial driver installation can hide the header. Reinstall the driver
through the organisation's normal path.

### `driver.nouveau` error

Blacklist nouveau, rebuild the initramfs, reboot, then verify:

```bash
lsmod | grep nouveau   # should be empty
```

Follow the distribution/NVIDIA driver documentation; do not remove kernel
packages blindly.

### `driver.multiple_packages` error

More than one NVIDIA driver branch is installed (for example
`nvidia-driver-535` and `nvidia-driver-570`). Keep the branch matching the loaded
kernel module, remove the conflicting branch through apt during a maintenance
window, and reboot. The check lists the branch numbers and packages.

### `driver.dkms` error or warning

```bash
dkms status
ls /var/lib/dkms
journalctl -k | grep -i nvidia | tail
```

A failed DKMS build can leave a kernel without the NVIDIA module. Rebuild against
the running kernel or use the distribution's prebuilt driver path. No DKMS
entries is a warning, not proof of failure, if the driver is managed another way.

### `permissions.device_nodes` / `permissions.device_access`

- Missing `/dev/nvidia*` with GPUs visible usually means the driver/udev rules
  did not create nodes. Reload the driver or reboot.
- Access warnings mean the current user cannot read/write the device nodes. Run
  privileged commands with `sudo`; for containers use the NVIDIA runtime. Do not
  `chmod 777 /dev/nvidia*` as a workaround.

### `toolkit.installed` / `toolkit.configured` errors

Official toolkit installation:

<https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html>

Configure Docker:

```bash
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
docker info | grep -i runtime
```

If `configure` reports that `nvidia-ctk` is missing, install the toolkit first.
If Docker restart is skipped (`--no-restart`), run it manually.

### `toolkit.container_cli` warning

`nvidia-container-cli info` failed. Check `nvidia-container-cli --version`, the
toolkit package set, and GPU visibility. Newer installations can use
`nvidia-ctk` for configuration while the container CLI is still expected for
diagnostics.

### `docker.installed` / `docker.daemon` errors

```bash
docker --version
sudo systemctl status docker --no-pager
sudo systemctl enable --now docker
```

Permission denied while connecting to `/var/run/docker.sock` means the operator
lacks Docker access. Use `sudo` or have an administrator grant access
deliberately. This tool does not modify group membership.

### `docker.nvidia_runtime` error

The Docker daemon is running but `Runtimes` does not contain `nvidia`. Run the
official `nvidia-ctk runtime configure --runtime=docker` command (or
`gpu-bootstrap configure --component runtime --yes`), then restart Docker.
Inspect the config:

```bash
jq . /etc/docker/daemon.json
docker info --format '{{json .Runtimes}}'
```

If the file is invalid JSON, do not overwrite blindly. The tool refuses without
`--force`; either repair it or allow a backed-up replacement:

```bash
sudo gpu-bootstrap configure --component runtime --force --yes
```

Restore a known-good backup:

```bash
sudo gpu-bootstrap configure --component runtime \
  --restore-docker-config /etc/docker/daemon.json.gpu-bootstrap.<stamp>.bak --yes
```

Backups are siblings named
`daemon.json.gpu-bootstrap.YYYYMMDDTHHMMSSZ.bak` (plus `.1`, `.2` if needed).

### `dcgm.installed`, `dcgm.service`, `dcgm.exporter` warnings

These are optional monitoring checks. Install via the official NVIDIA package
repository, which the operator must configure:

<https://docs.nvidia.com/datacenter/dcgm/latest/installation.html>

- DCGM runtime package depends on the CUDA major version; the tool uses the
  version reported by `nvidia-smi`.
- The exporter uses the documented `datacenter-gpu-manager-exporter` package.
- Enable services with `gpu-bootstrap configure --component dcgm --yes` and
  `--component monitoring --yes`.
- If the package is not in configured repositories, `install` reports
  `unsupported` with exit `4`; it does not invent a repository or package.
- Port 9400 is a Prometheus endpoint. Do not expose it publicly; this tool does
  not add authentication.

### `storage.disk_space` / `storage.memory`

Adjust thresholds only after understanding workload needs:

```bash
gpu-bootstrap validate --min-free-disk-gb 100 --min-free-memory-gb 16
```

Default thresholds live in YAML and can be overridden by environment variables.
Free GPU memory is different from host memory; check `gpu.memory` and the
workload manager.

### `container.gpu_access`

If `--container` was not passed, the result is `unknown` and non-blocking.
When requested:

- the default image is selected only from local NVIDIA CUDA images;
- no image is pulled; pass `--container-image` with a local image that contains
  `nvidia-smi`;
- the probe runs `docker run --rm --pull=never --gpus all IMAGE nvidia-smi -L`;
- `unknown` means the image was unavailable or the result was inconclusive;
- `error` means the container clearly could not access GPUs (runtime, daemon, or
  GPU error).

A container seeing fewer GPUs than the host triggers a warning; check
`--gpus` selection, `NVIDIA_VISIBLE_DEVICES`, and MIG configuration.

## Configuration and usage errors

- `--config` must appear before the command; Typer treats trailing global
  options as command options.
- Unknown YAML keys are rejected. Run `config validate` and fix the exact field.
- `${VAR}` without a default and without an environment value is an error. Add a
  default or export the variable.
- `--container-image` without `--container` exits `3`.
- `--section` accepts `gpu`, `os`, `software`, `all`.
- `report --json` cannot be combined with `report --format markdown`.
- Apply through the CLI requires `--yes`; direct service calls also verify root.

## Installation log unavailable

Default log: `/var/log/gpu-bootstrap/install.log`.

- Dry run: if the default path is not writable, the plan still prints and the
  unavailable log is noted. This is intentional so non-root previews work.
- Apply: the command refuses before changing anything when the log cannot be
  opened. Use `--log-file /writable/path` or run with `sudo`.

Inspect JSONL:

```bash
sudo jq -c 'select(.event | startswith("command"))' /var/log/gpu-bootstrap/install.log
```

## macOS and CPU-only Linux

Expected:

- `os.supported` error (macOS/Debian) or `os.architecture` if unknown;
- `gpu.*` errors with no NVIDIA hardware;
- `toolkit.*` and Docker checks may pass if installed, but the node is not
  inference-ready without a GPU;
- `install`/`configure` exit `4` unless on supported Ubuntu.

This is graceful behavior, not a bug. Use `report --demo` for deterministic
examples without hardware.

## Rollback guidance

```bash
gpu-bootstrap install --component driver --print-rollback
gpu-bootstrap configure --component runtime --print-rollback
```

The output is guidance, not execution. Driver rollback is not automated.
Docker package removal can delete containers/images; prefer a host snapshot.
For runtime config, restore the timestamped backup and restart Docker during a
maintenance window.

## Getting help

Include the version, OS/kernel, command, exit code, and relevant check JSON with
secrets removed. Do not attach full logs if they may contain sensitive paths.
See `SECURITY.md` for private vulnerability reporting.