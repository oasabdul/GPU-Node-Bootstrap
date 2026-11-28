# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | yes |
| older | best effort; upgrade to 0.1.x |

## Reporting a vulnerability

Do not open a public issue for a vulnerability. Use the repository's private
GitHub Security Advisory flow ("Security" → "Report a vulnerability") for the
`oasabdul/GPU-Node-Bootstrap` repository. Include:

- affected version and command;
- host platform and privilege level;
- minimal reproduction using synthetic data (never a real token or private key);
- whether a write occurred and what backup exists;
- expected and actual behavior.

If a private advisory is unavailable, contact the collection maintainer through
the same private channel used for the wider private AI infrastructure
collection. Do not include live credentials in any report.

## Scope

In scope:

- command injection, argument handling, path traversal, or unsafe shell use;
- unintended host changes during `detect`, `inspect`, `validate`, `report`, or
  `doctor`;
- failure to require `--yes`/root for apply, failure to back up Docker config,
  or failure to restore after a failed `nvidia-ctk` operation;
- secret leakage in logs, JSON reports, evidence, or installation logs;
- unsafe package/repository selection, image pulling, or service operations;
- incorrect readiness claims that could cause a production deployment to
  proceed on an unready node.

Out of scope:

- vulnerabilities in NVIDIA drivers, CUDA, DCGM, Docker, Ubuntu, or other
  upstream components; report those upstream;
- physical attacks or malicious root users (root can bypass this tool);
- insecure operator choices such as `--force`, running untrusted `apt`
  repositories, or exposing port 9400 publicly.

## Safety model

- Discovery and validation are read-only.
- Installation/configuration uses explicit plans. Dry-run is the default; apply
  requires `--yes` and root.
- Every Docker configuration mutation is backed up first, validated as a JSON
  object, and restored on failure. Invalid existing config is refused without
  `--force`.
- The tool refuses to replace a working NVIDIA driver automatically.
- Container GPU validation requires explicit `--container`, uses a local image,
  and passes `--pull=never`. It cannot pull images.
- No credentials are read or stored. `HF_TOKEN`, `OPENAI_API_KEY`, and similar
  variables are not used by this tool.
- Raw command output is excluded from JSON unless `--verbose` or `--debug` is
  enabled, and is redacted before entering evidence.

## Secrets and logs

- Source, tests, examples, and fixtures contain synthetic values only.
- The installation log contains planned commands, return codes, paths, and
  timestamps. It must not contain credentials; packaging actions shown by the
  tool do not include secrets.
- `.env.example` contains safe placeholders and no real credentials.
- Do not put secrets in YAML. Use `${VAR}` interpolation with an environment or
  a secrets manager.

## Supply chain

- Package dependencies are declared with bounded version ranges and locked with
  `uv.lock` for CI and reproducible development.
- Repository keys and URLs are the official Docker, NVIDIA, and Ubuntu sources.
- Package installation is visible in dry-run output. Operators should pin
  package versions using their own apt preferences when their change process
  requires it.
- DCGM and DCGM Exporter installation requires the NVIDIA CUDA package
  repository to be configured by the operator; this tool does not silently add
  that repository. If a documented package is unavailable, the component is
  reported as unsupported with an official link.

## Privilege and isolation limitations

- Apply operations run as root and can install kernel drivers, change Docker
  configuration, and enable system services. Use a maintenance window, host
  snapshot, and tested rollback for production.
- Docker daemon access is effectively root-equivalent. This tool does not
  create a `docker` group or add users to one.
- DCGM Exporter exposes a network metrics endpoint; it is not authenticated by
  this tool and must not be exposed publicly.
- Software isolation (containers, namespaces, cgroups) is not equivalent to
  physical isolation. Do not use it as a substitute for dedicated hardware when
  a threat model requires physical separation.
- `--force` can replace unrecognised or invalid configuration files after a
  backup. It is an explicit operator decision and can break an existing
  production configuration.

## Known limitations

- Install/configure support is limited to Ubuntu 22.04/24.04 LTS. New distros
  require an adapter and are not silently guessed.
- Driver installation uses Ubuntu's `ubuntu-drivers` recommendation and refuses
  to replace an already loaded driver. Automated driver rollback is not
  provided; use a host snapshot and vendor guidance.
- DCGM package availability depends on the operator-configured NVIDIA
  repository. The tool reports unsupported rather than inventing package names.
- The container check verifies that a local image can see GPUs with
  `nvidia-smi -L`; it does not run model inference or prove application-level
  readiness.
- Read-only detection on macOS is best effort; no install/configure support is
  provided there.

## Security testing

- Default tests never execute host-changing commands.
- Parser and check tests include missing-tool, permission-denied, malformed
  output, unsupported-distro, conflicting-driver, and invalid-JSON cases.
- Installation tests assert dry-run safety, refusal without `--yes`, idempotency,
  backups, restore-on-failure, and append-only logging with in-memory ports.

Copyright 2026 Abdul Rahman. Licensed under Apache-2.0.