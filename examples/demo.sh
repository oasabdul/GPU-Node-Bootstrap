#!/usr/bin/env bash
# Deterministic demo. Runs without NVIDIA hardware and never probes the host
# for the report fixture.
set -euo pipefail

cd "$(dirname "$0")/.."

if command -v gpu-bootstrap >/dev/null 2>&1; then
  CLI=(gpu-bootstrap)
else
  CLI=(uv run gpu-bootstrap)
fi

printf '\n== detect --json ==\n'
"${CLI[@]}" detect --json | python3 -m json.tool

printf '\n== report --demo ==\n'
"${CLI[@]}" report --demo

printf '\n== validate --json (may be non-zero on a host without NVIDIA) ==\n'
"${CLI[@]}" validate --json || true

printf '\nDemo complete. The report above is a fixture, not live readiness evidence.\n'