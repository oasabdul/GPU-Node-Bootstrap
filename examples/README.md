# Examples

## Deterministic demo

```bash
./examples/demo.sh
# or, from anywhere with the package installed:
gpu-bootstrap detect --json | python3 -m json.tool
gpu-bootstrap report --demo
gpu-bootstrap validate --json || true
```

`report --demo` runs the real validation engine against
`src/gpu_node_bootstrap/reporting/demo.py` and never probes the host. The
`generated_at` timestamp is fixed so JSON/text/Markdown snapshots are stable.

## Configuration

```bash
gpu-bootstrap --config examples/config/gpu-bootstrap.yaml config validate
gpu-bootstrap --config examples/config/gpu-bootstrap.yaml validate --json
```

The example targets a four-H100 node. Lower `min_free_disk_gb` for small hosts
if 50 GiB is not appropriate.

## Fixtures

`examples/fixtures/` contains sanitized, realistic command output used in the
README and for manual parser inspection. They are not live host data. Tests use
the same shapes under `tests/fixtures/`; some examples are duplicated for
reader convenience.

Never place production hostnames, UUIDs, tokens, or paths from a privileged
environment into examples without sanitizing them.

## Safe installation walkthrough

```bash
# Read-only first
gpu-bootstrap detect --json > /tmp/pre-detect.json
gpu-bootstrap validate --json > /tmp/pre-validate.json || true

# Preview every exact command; no root and no changes
gpu-bootstrap install --dry-run
gpu-bootstrap configure --component runtime --dry-run

# Apply only during a maintenance window with a host snapshot
sudo gpu-bootstrap install --component toolkit --yes
sudo gpu-bootstrap configure --component runtime --yes

# Re-check and retain evidence
sudo gpu-bootstrap validate --strict --json > /tmp/post-validate.json
gpu-bootstrap report --json --output /var/lib/gpu-bootstrap/readiness.json
```

Do not run the apply steps automatically in CI. See `docs/usage.md` and
`docs/installation.md`.