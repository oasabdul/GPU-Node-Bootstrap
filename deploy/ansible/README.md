# Ansible deployment notes

The playbook is a read-only baseline by default. It does not install NVIDIA
drivers implicitly, add repositories, or apply package changes unless
`gpu_bootstrap_apply=true` and a non-empty component list are supplied.

## Prerequisites

- Control node with Ansible and the target hosts reachable over SSH.
- Ubuntu 22.04/24.04 LTS with Python 3.11+ available to create a venv.
- A built wheel: `uv build` → `dist/gpu_node_bootstrap-0.1.0-py3-none-any.whl`.
- Root or passwordless sudo for the automation user.
- An appropriate `gpu_bootstrap_config` on each node if you want non-default
  thresholds; the file is not created by this playbook.

## Example

Read-only readiness collection:

```bash
ansible-playbook -i inventory.example.yml playbook.yml \
  -e gpu_bootstrap_wheel=/secure/artifacts/gpu_node_bootstrap-0.1.0-py3-none-any.whl
```

Fail the play when a node is not ready:

```bash
ansible-playbook -i inventory.example.yml playbook.yml \
  -e gpu_bootstrap_wheel=/secure/artifacts/gpu_node_bootstrap-0.1.0-py3-none-any.whl \
  -e gpu_bootstrap_require_ready=true
```

Apply selected components after reviewing a preview and taking a host snapshot:

```bash
ansible-playbook -i inventory.example.yml playbook.yml \
  -e gpu_bootstrap_wheel=/secure/artifacts/gpu_node_bootstrap-0.1.0-py3-none-any.whl \
  -e gpu_bootstrap_apply=true \
  -e '{"gpu_bootstrap_components": ["toolkit", "docker"]}'
```

The playbook runs each component separately so a failure is attributable. The
tool itself still refuses apply without `--yes`, requires root, backs up
`daemon.json`, and logs to `/var/log/gpu-bootstrap/install.log`.

## What this playbook does not do

- It does not configure the NVIDIA CUDA apt repository required for DCGM
  packages.
- It does not install or replace drivers by default; the `driver` component is
  an explicit destructive choice.
- It does not configure Prometheus, Grafana, or DCGM Exporter authentication.
- It does not manage firewall exposure for port 9400.
- It does not create a remote Git repository or push artifacts.
- It does not use `shell` for variable expansion; commands are argv lists.

## Verification

Review these files on each node after a run:

- `/var/lib/gpu-bootstrap/detect.json`
- `/var/lib/gpu-bootstrap/readiness.json`
- `/var/lib/gpu-bootstrap/readiness-after-apply.json` when apply ran
- `/var/log/gpu-bootstrap/install.log`

The JSON reports include no credentials. Do not publish verbose reports without
reviewing redacted output.