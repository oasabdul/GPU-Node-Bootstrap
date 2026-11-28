# GPU Node Readiness Report

- **Overall:** `READY`
- **Host:** `gpu-01`
- **Node ID:** `gpu-01` (config)
- **Generated:** `2026-11-28T00:00:00+00:00`
- **Mode:** `demo`

## System

| Field | Value |
|---|---|
| OS | ubuntu 24.04 |
| Kernel | 6.8.0-45-generic |
| Architecture | x86_64 |
| CPU | Intel(R) Xeon(R) Gold 6338 CPU @ 2.00GHz |
| Memory | 1024.0 GiB |

## GPUs

| # | Name | Memory | Compute | Temperature | Power | UUID |
|---|---|---|---|---|---|---|
| 0 | NVIDIA H100 80GB HBM3 | 79.6 GiB | 9.0 | 32C | 96W | `GPU-6f1c2a4e-2e84-4a18-9c1a-6a6f2f1a3d01` |
| 1 | NVIDIA H100 80GB HBM3 | 79.6 GiB | 9.0 | 33C | 98W | `GPU-7a2d3b5f-3f95-4b29-8d2b-7b7f3a2b4e02` |
| 2 | NVIDIA H100 80GB HBM3 | 79.6 GiB | 9.0 | 34C | 100W | `GPU-8b3e4c60-4a06-4c3a-9e3c-8c804b3c5f03` |
| 3 | NVIDIA H100 80GB HBM3 | 79.6 GiB | 9.0 | 35C | 102W | `GPU-9c4f5d71-5b17-4d4b-8f4d-9d915c4d6a04` |

## Checks

| Status | Required | Check | Message |
|---|---|---|---|
| `ok` | yes | `os.supported` | Ubuntu 24.04 LTS is supported |
| `ok` | yes | `os.architecture` | architecture x86_64 is supported |
| `ok` | no | `os.kernel` | kernel 6.8.0-45-generic meets the 5.15 baseline |
| `ok` | yes | `gpu.nvidia_smi` | nvidia-smi 570.124.06 is functional |
| `ok` | yes | `gpu.devices_present` | 4 NVIDIA GPU(s) detected: NVIDIA H100 80GB HBM3 |
| `ok` | yes | `gpu.driver_loaded` | NVIDIA driver 570.124.06 is loaded |
| `ok` | yes | `gpu.cuda_reported` | nvidia-smi reports CUDA compatibility with CUDA 12.8 |
| `ok` | no | `gpu.memory` | GPU memory reported: 79.6 GiB, 79.6 GiB, 79.6 GiB, 79.6 GiB |
| `ok` | no | `gpu.thermal` | GPU thermals normal (max 35C, limit 85C) |
| `ok` | no | `gpu.architecture` | GPU architecture Hopper (compute 9.0, 9.0, 9.0, 9.0) |
| `ok` | no | `gpu.pci_visibility` | lspci sees 4 NVIDIA GPU controller(s), matching nvidia-smi |
| `ok` | no | `gpu.topology` | GPU topology detected with 12 NVLink connection(s) |
| `ok` | yes | `permissions.device_nodes` | 7 NVIDIA device node(s) present |
| `ok` | no | `permissions.device_access` | current user can read and write the NVIDIA device nodes |
| `ok` | yes | `driver.nouveau` | nouveau is not loaded |
| `ok` | yes | `driver.multiple_packages` | one NVIDIA driver branch installed: 570 |
| `ok` | no | `driver.dkms` | 1 NVIDIA DKMS entr(y/ies) found |
| `ok` | yes | `toolkit.installed` | NVIDIA Container Toolkit 1.17.8 is installed |
| `ok` | yes | `toolkit.configured` | NVIDIA Docker runtime is registered in the Docker configuration |
| `ok` | no | `toolkit.container_cli` | nvidia-container-cli info succeeded |
| `ok` | yes | `docker.installed` | Docker 27.5.1 is installed |
| `ok` | yes | `docker.daemon` | Docker daemon is reachable |
| `ok` | yes | `docker.nvidia_runtime` | Docker has the NVIDIA runtime registered |
| `ok` | no | `dcgm.installed` | DCGM 4.1.1 is installed |
| `ok` | no | `dcgm.service` | nvidia-dcgm service is active |
| `ok` | no | `dcgm.exporter` | DCGM Exporter 4.1.1 is running |
| `ok` | yes | `storage.disk_space` | 1200.0 GiB free on / (threshold 50.0 GiB) |
| `ok` | no | `storage.memory` | 768.0 GiB host memory available (threshold 8.0 GiB) |
| `ok` | no | `network.interfaces` | 2 non-loopback interface(s) up: bond0, eno1 |
| `ok` | yes | `container.gpu_access` | container sees 4 NVIDIA GPU(s) via nvidia/cuda:12.4.1-base-ubuntu22.04 |

## Summary

- 30 checks: 30 ok, 0 warning, 0 error, 0 unknown
- Required failures: 0
- Basis: 26 measured, 4 derived, 0 estimated
