"""Deterministic demo fixture for a healthy four-GPU inference node.

The demo never probes the host. It constructs the same models that live
discovery produces and runs the real validation engine over them.
"""

from __future__ import annotations

from datetime import UTC, datetime

from gpu_node_bootstrap.config import GpuBootstrapConfig, default_config
from gpu_node_bootstrap.domain.models import (
    ContainerObservation,
    DiscoveryData,
    DiskInfo,
    DkmsEntry,
    DriverPackageInfo,
    GpuInfo,
    InterfaceInfo,
    PciDevice,
    ProbeInfo,
    ReadinessReport,
    SoftwareInfo,
    SoftwareItem,
    SystemInfo,
)
from gpu_node_bootstrap.validation.engine import build_readiness_report

DEMO_NOW = datetime(2026, 11, 28, 0, 0, 0, tzinfo=UTC)
DEMO_HOSTNAME = "gpu-01"
DEMO_NODE_ID = "gpu-01"
_GIB = 1024**3

_GPU_NAMES = (
    "NVIDIA H100 80GB HBM3",
    "NVIDIA H100 80GB HBM3",
    "NVIDIA H100 80GB HBM3",
    "NVIDIA H100 80GB HBM3",
)
_GPU_UUIDS = (
    "GPU-6f1c2a4e-2e84-4a18-9c1a-6a6f2f1a3d01",
    "GPU-7a2d3b5f-3f95-4b29-8d2b-7b7f3a2b4e02",
    "GPU-8b3e4c60-4a06-4c3a-9e3c-8c804b3c5f03",
    "GPU-9c4f5d71-5b17-4d4b-8f4d-9d915c4d6a04",
)
_PCI = (
    "00000000:07:00.0",
    "00000000:47:00.0",
    "00000000:87:00.0",
    "00000000:C7:00.0",
)


def demo_software() -> SoftwareInfo:
    return SoftwareInfo(
        driver=SoftwareItem(
            name="driver",
            installed=True,
            version="570.124.06",
            path="/proc/driver/nvidia/version",
            detail="loaded NVIDIA kernel module reported by procfs; version confirmed by nvidia-smi",
        ),
        cuda=SoftwareItem(
            name="cuda",
            installed=True,
            version="12.8",
            detail="maximum CUDA version reported by nvidia-smi; not inferred from driver version",
        ),
        container_toolkit=SoftwareItem(
            name="container_toolkit",
            installed=True,
            version="1.17.8",
            path="/usr/bin/nvidia-ctk",
            detail="nvidia-container-cli info succeeded",
        ),
        docker=SoftwareItem(
            name="docker",
            installed=True,
            version="27.5.1",
            path="/usr/bin/docker",
            detail="daemon reachable; runtimes: io.containerd.runc.v2, nvidia, runc",
        ),
        docker_gpu_runtime=SoftwareItem(
            name="docker_gpu_runtime",
            installed=True,
            path="/etc/docker/daemon.json",
            detail="nvidia runtime registered; default runtime: runc",
        ),
        nvidia_smi=SoftwareItem(
            name="nvidia_smi",
            installed=True,
            version="570.124.06",
            path="/usr/bin/nvidia-smi",
        ),
        dcgm=SoftwareItem(
            name="dcgm",
            installed=True,
            version="4.1.1",
            path="/usr/bin/dcgmi",
            detail="4 GPU(s) discovered by DCGM; nvidia-dcgm service active",
        ),
        dcgm_exporter=SoftwareItem(
            name="dcgm_exporter",
            installed=True,
            version="4.1.1",
            path="/usr/bin/dcgm-exporter",
            detail="dcgm-exporter process running; listening on :9400",
        ),
        container_gpu_access=SoftwareItem(
            name="container_gpu_access",
            installed=True,
            detail="4 GPU(s) visible inside nvidia/cuda:12.4.1-base-ubuntu22.04",
        ),
    )


def demo_gpus() -> list[GpuInfo]:
    return [
        GpuInfo(
            index=index,
            name=name,
            uuid=_GPU_UUIDS[index],
            pci_bus_id=_PCI[index],
            memory_total_bytes=81_559 * 1024**2,
            memory_used_bytes=(1_280 + index * 64) * 1024**2,
            utilization_percent=3.0 + index,
            temperature_c=32.0 + index,
            power_draw_w=95.5 + index * 2,
            power_limit_w=700.0,
            power_max_w=700.0,
            driver_version="570.124.06",
            compute_capability="9.0",
            architecture="Hopper",
            topology={f"GPU{peer}": "X" if peer == index else "NV18" for peer in range(4)},
        )
        for index, name in enumerate(_GPU_NAMES)
    ]


def demo_system() -> SystemInfo:
    return SystemInfo(
        os="linux",
        distro="ubuntu",
        version="24.04",
        codename="noble",
        kernel="6.8.0-45-generic",
        architecture="x86_64",
        cpu_model="Intel(R) Xeon(R) Gold 6338 CPU @ 2.00GHz",
        cpu_count=128,
        memory_bytes=1024 * _GIB,
        memory_available_bytes=768 * _GIB,
        disks=[
            DiskInfo(
                filesystem="/dev/nvme0n1p2",
                mount="/",
                total_bytes=1_800 * _GIB,
                used_bytes=600 * _GIB,
                available_bytes=1_200 * _GIB,
                percent_used=33.3,
            ),
            DiskInfo(
                filesystem="/dev/nvme1n1",
                mount="/var/lib/pai",
                total_bytes=7_000 * _GIB,
                used_bytes=1_600 * _GIB,
                available_bytes=5_400 * _GIB,
                percent_used=22.9,
            ),
        ],
        interfaces=[
            InterfaceInfo(
                name="bond0",
                state="up",
                addresses=["10.20.0.11", "2001:db8:20::11"],
                mac="3c:fd:fe:aa:bb:01",
                mtu=9000,
            ),
            InterfaceInfo(
                name="eno1",
                state="up",
                addresses=["192.168.20.11"],
                mac="3c:fd:fe:aa:bb:02",
                mtu=1500,
            ),
        ],
        supported_os=True,
    )


def _probes() -> list[ProbeInfo]:
    commands = {
        "nvidia-smi.query": "nvidia-smi --query-gpu=name,uuid,pci.bus_id,... --format=csv,noheader,nounits",
        "nvidia-smi.header": "nvidia-smi",
        "nvidia-smi.list": "nvidia-smi -L",
        "nvidia-smi.topo": "nvidia-smi topo -m",
        "nvidia-smi.version": "nvidia-smi --version",
        "lspci": "lspci -D",
        "nvidia-ctk.version": "nvidia-ctk --version",
        "nvidia-container-cli.info": "nvidia-container-cli info",
        "docker.version.json": "docker version --format {{json .}}",
        "docker.info.json": "docker info --format {{json .}}",
        "dcgmi.version": "dcgmi --version",
        "dcgmi.discovery": "dcgmi discovery -l",
        "systemctl.nvidia-dcgm": "systemctl is-active nvidia-dcgm",
        "dcgm-exporter.version": "dcgm-exporter --version",
        "pgrep.dcgm-exporter": "pgrep -af dcgm-exporter",
        "lsof.dcgm-exporter": "lsof -nP -iTCP:9400 -sTCP:LISTEN",
        "dpkg.nvidia": "dpkg-query -W ...",
        "lsmod": "lsmod",
        "dkms.status": "dkms status",
        "docker.image.inspect": "docker image inspect --format {{.Id}} image",
        "docker.run.gpu": "docker run --rm --pull=never --gpus all IMAGE nvidia-smi -L",
    }
    return [
        ProbeInfo(id=probe_id, command=command, status="ok", message="exit 0", exit_code=0)
        for probe_id, command in commands.items()
    ]


def build_demo_data(*, config: GpuBootstrapConfig | None = None) -> DiscoveryData:
    config = config or default_config()
    gpus = demo_gpus()
    pci_devices = [
        PciDevice(
            address=gpu.pci_bus_id or "",
            device_class="3D controller",
            description="NVIDIA Corporation GH100 [H100 SXM5 80GB] (rev a1)",
            vendor_id="10de",
            device_id="2330",
        )
        for gpu in gpus
    ]
    return DiscoveryData(
        generated_at=DEMO_NOW,
        hostname=DEMO_HOSTNAME,
        system=demo_system(),
        gpus=gpus,
        software=demo_software(),
        probes=_probes(),
        driver_packages=[
            DriverPackageInfo(name="nvidia-driver-570", version="570.124.06", status="ii "),
        ],
        driver_packages_known=True,
        nouveau_loaded=False,
        dkms_available=True,
        dkms_entries=[
            DkmsEntry(
                module="nvidia",
                version="570.124.06",
                kernel="6.8.0-45-generic",
                state="installed",
            )
        ],
        device_nodes=[
            "/dev/nvidia0",
            "/dev/nvidia1",
            "/dev/nvidia2",
            "/dev/nvidia3",
            "/dev/nvidiactl",
            "/dev/nvidia-uvm",
            "/dev/nvidia-uvm-tools",
        ],
        device_access=True,
        nvidia_pci_devices=pci_devices,
        topology_available=True,
        cuda_version="12.8",
        dcgm_service_state="active",
        dcgm_exporter_process=True,
        dcgm_exporter_port=True,
        container=ContainerObservation(
            requested=True,
            image="nvidia/cuda:12.4.1-base-ubuntu22.04",
            attempted=True,
            visible=True,
            gpu_count=4,
            detail="4 GPU(s) visible inside nvidia/cuda:12.4.1-base-ubuntu22.04",
        ),
    )


def build_demo_report(config: GpuBootstrapConfig | None = None) -> ReadinessReport:
    resolved_config = config or default_config()
    return build_readiness_report(
        build_demo_data(config=resolved_config),
        resolved_config,
        node_id=DEMO_NODE_ID,
        node_id_source="config",
        mode="demo",
    )
