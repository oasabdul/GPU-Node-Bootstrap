# Example fixtures

Sanitized copies of realistic command output used for documentation and manual
parser inspection. They contain synthetic host names and UUIDs.

| File | Source command |
|---|---|
| `nvidia_smi_query.csv` | `nvidia-smi --query-gpu=... --format=csv,noheader,nounits` |
| `nvidia_smi_full.txt` | `nvidia-smi` |
| `nvidia_smi_L.txt` | `nvidia-smi -L` |
| `nvidia_smi_topo.txt` | `nvidia-smi topo -m` |
| `lspci_D.txt` | `lspci -D` |
| `os_release_ubuntu_24.04.txt` | `/etc/os-release` |
| `docker_info.json` | `docker info --format '{{json .}}'` |
| `dcgmi_discovery.txt` | `dcgmi discovery -l` |

Tests use the full set in `tests/fixtures/`. These examples are not loaded by the
CLI; they are for operators and contributors. Do not treat them as evidence
about a live host.