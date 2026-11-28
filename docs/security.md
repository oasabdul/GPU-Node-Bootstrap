# Security

This document describes the security model for `gpu-node-bootstrap 0.1.x`.
See the repository-level [SECURITY.md](../SECURITY.md) for reporting.

## Trust boundaries

- **Read-only path:** `detect`, `inspect`, `validate`, `report`, `doctor`, and
  `config validate` run commands but make no host changes (aside from optional
  log/output files the operator requests).
- **Apply path:** `install --yes` and `configure --yes` run privileged apt,
  systemd, and Docker operations. Root is required.
- **External inputs:** YAML configuration, CLI flags, command output from
  installed tools, and files such as `/etc/os-release`, `/etc/docker/daemon.json`,
  `/proc`, and `/sys`.
- **No credentials:** the tool reads no API keys, tokens, passwords, or private
  keys. It does not use `HF_TOKEN`, `OPENAI_API_KEY`, or similar variables.

## Privilege model

- Apply requires root; read-only commands do not.
- Docker daemon access is effectively root-equivalent. The tool does not add
  users to a `docker` group or change socket permissions.
- The tool does not create or modify sudoers, PAM, SSH, or user accounts.
- Package operations, service changes, and Docker restarts are explicit plan
  actions visible in dry-run output. Nothing is wrapped in a shell.
- The NVIDIA driver component is excluded from the default component set, never
  replaces a loaded driver, and prints a reboot warning.

## Secrets and logging

- No plaintext secret is stored in source, tests, examples, fixtures, logs, or
  images.
- `.env.example` has placeholders only.
- Configuration supports `${VAR}` interpolation; secrets belong in a protected
  environment or secrets manager, not in YAML.
- Log fields are redacted for authorization headers, token/key/password
  assignments, common token prefixes, and sensitive home-directory paths.
- Raw command output is excluded from reports unless `--verbose`/`--debug` is
  used; when included, it is redacted and truncated.
- Installation logs contain command plans, paths, statuses, and return codes.
  They must never contain credentials. Packaging commands shown by this tool do
  not include secrets.

## Input handling

- Command execution uses argv arrays; no shell interpolation or `shell=True`.
- Configuration is loaded with `yaml.safe_load`, then validated by Pydantic with
  `extra="forbid"` at every level.
- Unknown keys, missing interpolation variables without defaults, invalid
  node IDs, and out-of-range thresholds are rejected.
- Report/output paths are expanded only with `~`; directories are created
  atomically by the filesystem adapter. A write failure exits `3` and does not
  print a traceback.
- Docker config and apt source content are parsed or matched before replacement.
  Unrecognised content requires `--force` and is backed up first.
- Container validation image names are passed as argv; no shell. The default
  selection only considers existing local NVIDIA images.

## Package and repository integrity

- Docker source/key use `https://download.docker.com/linux/ubuntu` and its GPG
  key.
- NVIDIA Container Toolkit source/key use
  `https://nvidia.github.io/libnvidia-container/...` and the documented apt
  instructions.
- DCGM and DCGM Exporter use documented package names and require an
  operator-configured NVIDIA CUDA repository. The tool does not silently add a
  CUDA repository.
- Package versions are selected by apt unless the operator pins them with apt
  preferences. The dry-run shows all package names.
- Dependencies are bounded in `pyproject.toml` and locked in `uv.lock`; CI
  installs from the lock file.

## Container GPU validation

- Only runs with explicit `--container`.
- Uses a local image; no `docker pull`.
- Runs `docker run --rm --pull=never --gpus all IMAGE nvidia-smi -L`.
- The selected image is chosen from locally present NVIDIA CUDA images; an
  explicit image is checked with `docker image inspect`.
- A failed image run may expose image filesystem contents only to the local
  operator's console/log, not to a remote service. Do not use untrusted images.
- This verifies GPU visibility, not model isolation or application security.

## Network exposure

- The tool makes no inbound network service.
- DCGM Exporter listens on `:9400` by default and is unauthenticated by upstream
  design. Restrict access with host firewall/network policy; do not expose it to
  the internet. This repository does not configure TLS or authentication.
- Docker ports published by user workloads are outside this tool's control.

## Supply-chain and operational risks

- Driver installation and kernel module replacement can break boot or GPU
  access. Use a host snapshot, console access, and a maintenance window.
- Docker package removal can delete containers and images. Rollback guidance is
  deliberately conservative.
- `--force` may replace invalid/unrecognised configuration after a backup. It is
  an explicit operator decision.
- Running this tool as root on a compromised host does not make the host safe;
  inspect the installation log and plans before applying.
- Software isolation (containers/namespaces/cgroups) is not equivalent to
  physical isolation. Use dedicated hardware when the threat model requires it.

## Security-relevant limitations

- Ubuntu 22.04/24.04 only for apply; other distros are rejected.
- DCGM packages depend on repositories configured outside this tool.
- Automated driver rollback is not provided.
- Container validation does not prove application-level inference readiness.
- The demo is a fixture; `mode: demo` must never be treated as evidence about a
  live host.
- Detection on macOS is best effort and cannot validate Ubuntu package policy.

## Hardening checklist for operators

- Run read-only commands as a non-root operator; use `sudo` only for apply.
- Keep `/etc/docker/daemon.json` under configuration management and review
  backups.
- Pin package versions with apt preferences where change control requires it.
- Restrict outbound access to approved package repositories.
- Restrict port 9400 to the observability network.
- Keep driver, CUDA, DCGM, and Docker within NVIDIA/Docker support matrices.
- Retain installation logs and readiness reports with deployment artifacts.
- Do not use `--force` on production without a reviewed backup and restore plan.
- Never attach real tokens or sensitive command output to an issue.