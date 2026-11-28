# Integration Guide

`gpu-node-bootstrap` is repository 01 in the private AI infrastructure
collection. Its integration surface is deliberately small: read-only discovery
JSON, a readiness report file/JSON, and process exit codes.

See the collection-level [INTEGRATION.md](../../INTEGRATION.md) for the wider
flow.

## 1. Contract summary

| Producer | Consumer | Mechanism |
|---|---|---|
| `gpu-node-bootstrap detect --json` | humans, inventory tooling | `DiscoveryResult` JSON |
| `gpu-node-bootstrap validate --json` | CI gates | `ReadinessReport` JSON + exit code |
| `gpu-node-bootstrap report --json --output FILE` | 09 deployment kit, 10 diagnostics | stable report file |
| `gpu-bootstrap report --demo` | docs, examples, CI | deterministic fixture, `mode=demo` |

The JSON report includes `schema_version: "1.0"`. Consumers should ignore
unknown future fields and reject reports whose major schema version is
unsupported.

## 2. Readiness report

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-11-28T00:00:00Z",
  "host": "gpu-01",
  "node_id": "gpu-01",
  "node_id_source": "config",
  "mode": "live",
  "system": {
    "os": "linux",
    "distro": "ubuntu",
    "version": "24.04",
    "kernel": "6.8.0-45-generic",
    "architecture": "x86_64",
    "memory_bytes": 1099511627776,
    "supported_os": true
  },
  "gpus": [
    {
      "index": 0,
      "name": "NVIDIA H100 80GB HBM3",
      "uuid": "GPU-6f1c2a4e-2e84-4a18-9c1a-6a6f2f1a3d01",
      "pci_bus_id": "00000000:07:00.0",
      "memory_total_bytes": 85520809984,
      "compute_capability": "9.0",
      "architecture": "Hopper"
    }
  ],
  "software": {
    "driver": {"installed": true, "version": "570.124.06"},
    "cuda": {"installed": true, "version": "12.8"},
    "container_toolkit": {"installed": true, "version": "1.17.8"},
    "docker": {"installed": true, "version": "27.5.1"},
    "docker_gpu_runtime": {"installed": true},
    "dcgm": {"installed": true, "version": "4.1.1"}
  },
  "overall_status": "ready",
  "checks": [
    {
      "id": "gpu.devices_present",
      "category": "gpu",
      "status": "ok",
      "message": "4 NVIDIA GPU(s) detected: NVIDIA H100 80GB HBM3",
      "remediation": null,
      "evidence": {"count": 4},
      "measured": true,
      "basis": "measured",
      "required": true
    }
  ],
  "summary": {
    "total": 30,
    "ok": 30,
    "warning": 0,
    "error": 0,
    "unknown": 0,
    "required_failures": 0,
    "required_warnings": 0,
    "required_unverified": 0,
    "basis": {"measured": 26, "derived": 4, "estimated": 0}
  }
}
```

Shown truncated; see `tests/snapshots/demo_report.json` for a full example.

## 3. Status and exit-code mapping

| `overall_status` | Meaning | `validate` exit |
|---|---|---|
| `ready` | All required checks passed. | `0` |
| `degraded` | Warnings or optional failures; usable with caveats. | `2` |
| `unknown` | Required information was unavailable. | `2` |
| `not_ready` | A required check failed. | `1` |

`--strict` returns `1` for degraded/unknown. Configuration/usage errors are `3`;
commands that cannot operate in the environment return `4`. A consumer should
retain the JSON even for nonzero exit codes; `report` itself always returns `0`
when it renders successfully.

`mode` is `demo` for the fixture. Never use a demo report as evidence that a
live host is ready. Live reports use `mode: "live"`.

## 4. Consuming the report

CI gate:

```bash
if gpu-bootstrap validate --strict --json > readiness.json; then
  deploy
else
  cat readiness.json
  exit 1
fi
```

Inspect failures:

```bash
jq '.checks[] | select(.status != "ok") | {id,status,message,remediation}' readiness.json
```

Deployment kit recipe:

```bash
gpu-bootstrap report --json \
  --output /var/lib/gpu-bootstrap/readiness.json

jq -e '.overall_status == "ready"' /var/lib/gpu-bootstrap/readiness.json
```

Diagnostics can consume `checks` directly. Use check IDs as stable references;
messages and remediation are human-facing and may be refined in a patch release.

## 5. Discovery JSON

`detect --json` and `inspect --section all --json` return `DiscoveryResult`,
which is the same `system`, `gpus`, `software`, and probe metadata without
checks. It is useful for inventory and troubleshooting. `inspect` sections
return a smaller object with `schema_version`, `section`, host identity, and the
selected payload.

## 6. GPU identity

- Accounting should prefer the NVIDIA UUID (`gpus[].uuid`) over PCI bus ID.
- `node_id` is the configured stable identity. If absent, the hostname fallback
  appears in `host` and `node_id`, with `node_id_source: "hostname"`; do not use
  the hostname fallback as an accounting identity.
- `host` is a display name and may differ from the configured node ID.

## 7. Contract stability

- `schema_version` is included in every public JSON object.
- Field names and check IDs are stable within a major release.
- New checks may be added; `summary.total` will change. Consumers should not
  hardcode 30.
- `basis` distinguishes measured/derived/estimated values; `estimated` is
  reserved and currently unused.
- Raw command output is absent unless the operator used `--verbose`/`--debug`;
  it may contain redacted paths and should be treated as sensitive.
- The demo fixture is versioned by snapshot tests; `generated_at` is fixed.

## 8. Security notes for consumers

- Reports contain no credentials.
- Do not publish verbose reports without reviewing redaction.
- Treat device UUIDs, hostnames, PCI topology, and package versions as
  infrastructure metadata.
- The tool has no HTTP service; integration is via files and exit codes.
- Installation logs are separate from readiness reports and are append-only.

## 9. Relationship to other repositories

- **09 private-ai-deployment-kit:** can require `overall_status == ready` before
  deploying a profile; read node identity and GPU UUIDs.
- **10 inference-capacity-diagnostics:** can compare bootstrap baseline (driver,
  CUDA report, toolkit, DCGM) with live diagnostics.
- **04 observability:** DCGM Exporter checks tell the observability stack whether
  port 9400 should be scraped; this repo does not configure Prometheus.
- **11 security:** this tool does not manage tenant keys or authentication; it
  validates host readiness only.