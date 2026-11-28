# Installation

## Supported environments

| Operation | Supported |
|---|---|
| `detect`, `inspect`, `validate`, `report`, `doctor` | Linux (Ubuntu priority) and macOS, read-only |
| JSON/Markdown reports | any Python 3.11+ host |
| `install`, `configure` apply | Ubuntu 22.04 LTS or 24.04 LTS, x86_64 or aarch64, root |
| Real apt/Docker mutations | Ubuntu only; never in the default test suite |

Other Linux distributions can run read-only discovery. Installation is
explicitly refused with exit code `4`; add a distro adapter to extend support.

## Python and package installation

### Development or local use

```bash
cd gpu-node-bootstrap
uv venv
uv pip install -e '.[dev]'
uv run gpu-bootstrap version
```

`gpu-bootstrap` is installed as a console script in `.venv/bin`. Use
`uv run gpu-bootstrap ...` or activate the virtual environment.

### Build a wheel

```bash
uv build
ls dist/
```

The wheel is self-contained for this package and declares these runtime
dependencies: `typer`, `pydantic`, `rich`, and `PyYAML`. `psutil` is optional and
not required.

Install the wheel in a dedicated environment:

```bash
uv tool install dist/gpu_node_bootstrap-0.1.0-py3-none-any.whl
gpu-bootstrap version
```

Or:

```bash
python3 -m venv /opt/gpu-bootstrap/venv
sudo /opt/gpu-bootstrap/venv/bin/pip install dist/gpu_node_bootstrap-0.1.0-py3-none-any.whl
sudo ln -s /opt/gpu-bootstrap/venv/bin/gpu-bootstrap /usr/local/bin/gpu-bootstrap
```

Do not use `pip install --break-system-packages` on an Ubuntu system Python when
a dedicated environment or `uv tool` is possible.

## Node prerequisites

Read-only commands need no special privileges. Installation and configuration
require:

- Ubuntu 22.04 LTS or 24.04 LTS.
- `sudo`/root for apt, systemd, and Docker config changes.
- A working NVIDIA driver for GPU validation. This repository does not install
  drivers by default and refuses to replace a loaded driver automatically.
- Network access to the official repositories for apply operations:
  `download.docker.com`, `nvidia.github.io` (toolkit), and the
  operator-configured NVIDIA CUDA repository for DCGM packages.

### Component prerequisites

| Component | What the tool does | Prerequisite |
|---|---|---|
| `driver` | Runs Ubuntu's documented `ubuntu-drivers install` after an explicit component selection and `--yes`; refuses if a driver is already loaded. | `ubuntu-drivers` present; host snapshot/reboot window. |
| `docker` | Adds the official Docker apt repository/key and installs Docker CE packages. | Ubuntu codename/architecture; no `docker.io` package conflict. |
| `toolkit` | Adds the official NVIDIA Container Toolkit repository/key and installs the toolkit package set. | Network, `gpg`, `curl`, `ca-certificates`. |
| `dcgm` | Installs the documented Ubuntu DCGM runtime package for the CUDA major reported by `nvidia-smi`. | NVIDIA CUDA apt repository configured by the operator; package visible to `apt-cache`. |
| `monitoring` | Installs the documented `datacenter-gpu-manager-exporter` package. | DCGM and NVIDIA CUDA apt repository. |

`monitoring` uses a package, not a container image. This avoids hardcoded image
tags and large pulls. If the package is not available in configured
repositories, the component is reported `unsupported` with the official link.

Official references:

- Ubuntu NVIDIA drivers:
  <https://ubuntu.com/server/docs/nvidia-drivers-installation>
- Docker Engine on Ubuntu:
  <https://docs.docker.com/engine/install/ubuntu/>
- NVIDIA Container Toolkit:
  <https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html>
- DCGM:
  <https://docs.nvidia.com/datacenter/dcgm/latest/installation.html>
- DCGM Exporter:
  <https://docs.nvidia.com/datacenter/dcgm/latest/installation/install-dcgm-exporter.html>

## First run

```bash
# Read-only discovery: safe on any host
gpu-bootstrap detect --json
gpu-bootstrap inspect --section all

# Readiness checks: exit 0 ready, 1 failed, 2 warnings, 4 unsupported
sudo gpu-bootstrap validate --json || true

# Full report from a fixture; no host probing
gpu-bootstrap report --demo

# Preview exact commands; no changes
gpu-bootstrap install --component toolkit
gpu-bootstrap configure --component runtime

# Apply with explicit confirmation
sudo gpu-bootstrap install --component toolkit --yes
sudo gpu-bootstrap configure --component runtime --yes
```

Dry-run is the default when `--yes` is absent. `--dry-run` forces a preview even
if `--yes` is supplied. An apply also requires root; a non-root apply exits `4`.

Component order for `install` without `--component` is `docker`, `toolkit`,
`dcgm`, `monitoring`. The driver is deliberately excluded from the default set.

## Configuration file

Place the optional configuration at `/etc/gpu-bootstrap/config.yaml` or pass
`--config` before the command. See
[configuration.md](configuration.md) and
[examples/config/gpu-bootstrap.yaml](../examples/config/gpu-bootstrap.yaml).

Validate it:

```bash
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml config validate
gpu-bootstrap --config /etc/gpu-bootstrap/config.yaml config validate --json
gpu-bootstrap config schema > /etc/gpu-bootstrap/schema.json
```

## Ansible

The example playbook assumes a local wheel copied to the node and a dedicated
Python environment:

```bash
ansible-playbook -i deploy/ansible/inventory.example.yml \
  deploy/ansible/playbook.yml \
  -e gpu_bootstrap_wheel=/path/gpu_node_bootstrap-0.1.0-py3-none-any.whl
```

By default the playbook runs read-only detection, validation, and reporting. Set
`-e gpu_bootstrap_apply=true` to preview/apply an install plan; even then the
playbook only calls `gpu-bootstrap install` with the components in
`gpu_bootstrap_components`. Review the playbook before fleet use. See
[deploy/ansible/README.md](../deploy/ansible/README.md).

## Upgrades

1. Run `gpu-bootstrap detect --json` before the change and retain the report.
2. Review `gpu-bootstrap install ... --dry-run` output; it shows exact commands.
3. Back up `/etc/docker/daemon.json` automatically or manually; use
   `--restore-docker-config` for a known-good copy.
4. Apply during a maintenance window with `--yes`.
5. Run `gpu-bootstrap validate --strict` and `doctor`.
6. Keep the installation log at `/var/log/gpu-bootstrap/install.log` (or
   `--log-file`).

## Uninstall and rollback

This tool is a CLI, not a daemon; removing the Python package does not undo host
changes. Review `gpu-bootstrap install --print-rollback` or
`gpu-bootstrap configure --print-rollback` and the rollback section of
[troubleshooting.md](troubleshooting.md).

- Docker runtime config: restore the timestamped
  `/etc/docker/daemon.json.gpu-bootstrap.<UTC>.bak` or use
  `gpu-bootstrap configure --component runtime --restore-docker-config FILE --yes`.
- Docker packages: removal is destructive to containers and local images; use a
  host snapshot rather than blind package removal.
- Driver: no automated rollback. Use Ubuntu/NVIDIA guidance, a snapshot, or a
  maintenance window. Reinstalling a kernel module can require a reboot.
- DCGM / exporter: disable the service and remove the package explicitly.
- Repository files and keyrings: remove only files you know this tool created.

## Limitations

- Installation support is Ubuntu LTS only; do not expect it to mutate other
  distributions.
- DCGM packages are not installed from a repository the tool adds; the operator
  must configure the NVIDIA CUDA repository.
- Package versions are selected by apt. Pin versions with apt preferences when
  your change-control process requires it.
- The tool does not configure Fabric Manager, NVSwitch, GPUDirect Storage, or
  Kubernetes GPU Operator. Those remain upstream responsibilities.
- `--force` allows replacement of invalid/unrecognised configuration after a
  backup. That is an explicit destructive decision.