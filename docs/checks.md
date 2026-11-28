# Checks Reference

Checks return `ok`, `warning`, `error`, or `unknown` and carry evidence. The
human validation renderer maps these to `PASS`, `WARN`, `FAIL`, and
`UNVERIFIED`. A check marked **required** contributes directly to readiness;
optional checks can degrade but not block a ready verdict unless they become
required by context.

Use `gpu-bootstrap checks [--json] [--category CATEGORY]` to list the registry
without probing the host. Each entry carries a stable ID, category,
required/optional severity, short description, remediation guidance, and an
optional condition describing checks that become required only in context.

## Readiness

| Condition | Overall | Exit (normal) | Exit (`--strict`) |
|---|---|---|---|
| required `error` | `not_ready` | `1` | `1` |
| required `warning` | `degraded` | `2` | `1` |
| required `unknown` | `unknown` | `2` | `1` |
| optional warning/error only | `degraded` | `2` | `1` |
| all required `ok` | `ready` | `0` | `0` |

`basis` is `measured` when the check is based on command/file measurements and
`derived` when it applies a judgement or mapping to those measurements. The
project does not present estimates as measurements.

## Table

| ID | Category | Required | Basis | Notes |
|---|---|---|---|---|
| `os.supported` | os | yes | derived | Ubuntu 22.04/24.04 LTS through the distro adapter. Other OSes are errors; read-only discovery still runs. |
| `os.architecture` | os | yes | derived | x86_64 or aarch64. |
| `os.kernel` | os | no | measured | Warning below the Ubuntu LTS 5.15 baseline; unknown if uname is unavailable. |
| `gpu.nvidia_smi` | gpu | yes | measured | Binary present and functional. Missing/failing commands are errors. |
| `gpu.devices_present` | gpu | yes | measured | At least one GPU parsed from `nvidia-smi --query-gpu`. |
| `gpu.driver_loaded` | driver | yes | measured | Driver version from `/proc/driver/nvidia/version` or the nvidia-smi header. |
| `gpu.cuda_reported` | cuda | yes | measured | CUDA version from the nvidia-smi header; never inferred from driver version. Warning if the header lacks it, unknown if nvidia-smi is unavailable. |
| `gpu.memory` | gpu | no | derived | Memory totals and already-used percentage; warning near the configured threshold. |
| `gpu.thermal` | gpu | no | measured | Temperature/power sanity; warning at/above the configured temperature or above maximum power. |
| `gpu.architecture` | gpu | no | derived | Compute capability mapped to an architecture; warning for pre-Volta. |
| `gpu.pci_visibility` | gpu | no | measured | `lspci` GPU controllers versus nvidia-smi GPU count; mismatch is a warning. |
| `gpu.topology` | gpu | no | measured | `nvidia-smi topo -m` availability and NVLink count. |
| `permissions.device_nodes` | permissions | Linux + GPUs | measured | `/dev/nvidia*` presence on Linux when GPUs are visible; missing is an error. |
| `permissions.device_access` | permissions | no | measured | Current user can read/write device nodes; warning otherwise. |
| `driver.nouveau` | driver | Linux | measured | Loaded nouveau conflicts with NVIDIA; error. |
| `driver.multiple_packages` | driver | Linux + known packages | measured | More than one installed NVIDIA driver branch is an error. One branch passes; a loaded driver without apt packaging warns. |
| `driver.dkms` | driver | no | measured | DKMS failures are errors; no entries warning; unavailable is unknown. |
| `toolkit.installed` | toolkit | yes | measured | `nvidia-ctk` or `nvidia-container-cli` detected. |
| `toolkit.configured` | toolkit | when toolkit installed | measured | `runtimes.nvidia` registered in Docker config/daemon. |
| `toolkit.container_cli` | toolkit | no | measured | `nvidia-container-cli info` success; failure warns. |
| `docker.installed` | docker | yes | measured | Docker binary and version. |
| `docker.daemon` | docker | when Docker installed | measured | `docker info` success. |
| `docker.nvidia_runtime` | docker | when Docker installed | measured | NVIDIA runtime visible to the daemon/config. |
| `dcgm.installed` | dcgm | no | measured | DCGM CLI/version/discovery; warning if absent (monitoring optional). |
| `dcgm.service` | dcgm | no | measured | `nvidia-dcgm` active/inactive/unknown. |
| `dcgm.exporter` | dcgm | no | measured | Exporter process or port 9400 listening; warning if absent. |
| `storage.disk_space` | storage | yes | measured | Free bytes on configured mount; below threshold is an error. |
| `storage.memory` | storage | no | measured | Available host memory; below threshold is a warning. |
| `network.interfaces` | network | no | measured | At least one non-loopback interface up; warning otherwise. |
| `container.gpu_access` | container | only with `--container` | measured | Local image runs `nvidia-smi -L` with `--gpus all` and `--pull=never`; unknown without a local image, error on clear GPU failure. |

## Remediation highlights

- **OS/architecture:** use supported Ubuntu LTS; add a distro adapter for a new
  target rather than forcing package operations.
- **nvidia-smi/driver:** install or repair the vendor/distribution driver;
  confirm `/proc/driver/nvidia/version`, kernel module, and reboot state.
- **nouveau:** blacklist, rebuild initramfs, reboot.
- **multiple driver packages:** retain one branch matching the kernel module.
- **DKMS:** rebuild against the running kernel; inspect `/var/lib/dkms`.
- **device nodes/access:** use `sudo` for privileged work and the NVIDIA runtime
  for containers; do not chmod devices to world-writable.
- **toolkit:** official repository installation; `nvidia-ctk runtime configure
  --runtime=docker`; restart Docker.
- **Docker daemon/runtime:** start Docker, grant access deliberately or use sudo,
  register the runtime, restart.
- **DCGM/exporter:** configure the NVIDIA CUDA repository, install the documented
  package, enable the service; monitoring is optional.
- **storage/memory:** free space, move model caches, add memory, or change
  thresholds deliberately.
- **container:** pass a local NVIDIA CUDA image containing `nvidia-smi`; never
  expect the tool to pull one.

## Evidence and raw output

Every check includes a structured `evidence` object (counts, versions, paths,
parsed values, and comparisons). Raw command output is never included by default.
With `--verbose` or `--debug`, selected raw outputs are redacted and added under
`evidence.raw_output`. Do not enable verbose mode on hosts whose command output
may contain sensitive paths unless you intend to share that report.

## Adding a check

Add it to `CHECKS` with its `description`, `remediation`, `required`, and
optional `condition` metadata, document the ID and required/basis choice in this
table, update the demo fixture if appropriate, and add tests across `ok`,
warning/error, and unavailable-evidence paths. Never claim `ok` without
evidence.