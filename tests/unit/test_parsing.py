"""Unit tests for every parser, driven by realistic fixtures."""

from __future__ import annotations

import pytest

from gpu_node_bootstrap.discovery.parsing import (
    ParseError,
    architecture_for_compute_capability,
    driver_branches,
    installed_packages,
    parse_apt_cache_policy,
    parse_dcgmi_discovery,
    parse_df_b1,
    parse_df_k,
    parse_dkms_status,
    parse_docker_info_json,
    parse_docker_info_text,
    parse_docker_version_json,
    parse_docker_version_text,
    parse_dpkg_query,
    parse_gpu_count_from_container_output,
    parse_ifconfig,
    parse_ip_addr_json,
    parse_lscpu,
    parse_lsmod,
    parse_lspci,
    parse_meminfo,
    parse_nvidia_smi_header,
    parse_nvidia_smi_listing,
    parse_nvidia_smi_query_csv,
    parse_nvidia_smi_version,
    parse_pgrep_output,
    parse_proc_driver_version,
    parse_systemctl_active,
    parse_topology,
    parse_ubuntu_drivers,
    parse_version_from_text,
    port_is_listening,
    select_local_nvidia_image,
)
from gpu_node_bootstrap.platform.distro import parse_os_release
from tests.support import fixture


def test_parse_os_release_quotes_and_plain_values():
    values = parse_os_release(fixture("os_release_ubuntu_24.04.txt"))
    assert values["ID"] == "ubuntu"
    assert values["VERSION_ID"] == "24.04"
    assert values["VERSION_CODENAME"] == "noble"
    assert values["PRETTY_NAME"] == "Ubuntu 24.04.1 LTS"


def test_parse_nvidia_csv():
    gpus = parse_nvidia_smi_query_csv(fixture("nvidia_smi_query.csv"))
    assert len(gpus) == 4
    assert gpus[0].name == "NVIDIA H100 80GB HBM3"
    assert gpus[0].uuid.startswith("GPU-")
    assert gpus[0].memory_total_bytes == 81559 * 1024**2
    assert gpus[0].memory_used_bytes == 1280 * 1024**2
    assert gpus[0].temperature_c == 32
    assert gpus[0].power_limit_w == 700
    assert gpus[0].compute_capability == "9.0"
    assert gpus[0].architecture == "Hopper"


def test_parse_nvidia_csv_missing_values():
    gpus = parse_nvidia_smi_query_csv(
        "GPU, GPU-1, 0000:01:00.0, [N/A], [N/A], [N/A], [N/A], [N/A], [N/A], [N/A], 570.1, 9.0\n"
    )
    assert gpus[0].memory_total_bytes is None
    assert gpus[0].utilization_percent is None
    assert gpus[0].compute_capability == "9.0"


def test_parse_nvidia_csv_rejects_malformed_row():
    with pytest.raises(ParseError, match="expected 12"):
        parse_nvidia_smi_query_csv("NVIDIA H100, GPU-1, 0000:01:00.0, 1, 2\n")


def test_compute_capability_architecture_mapping():
    assert architecture_for_compute_capability("9.0") == "Hopper"
    assert architecture_for_compute_capability("8.9") == "Ada Lovelace"
    assert architecture_for_compute_capability("8.0") == "Ampere"
    assert architecture_for_compute_capability("7.5") == "Turing"
    assert architecture_for_compute_capability("7.0") == "Volta"
    assert architecture_for_compute_capability("6.1") == "Pascal"
    assert architecture_for_compute_capability("12.0") == "Blackwell"
    assert architecture_for_compute_capability(None) is None


def test_parse_nvidia_header_and_version():
    header = parse_nvidia_smi_header(fixture("nvidia_smi_full.txt"))
    assert header.smi_version == "570.124.06"
    assert header.driver_version == "570.124.06"
    assert header.cuda_version == "12.8"
    values = parse_nvidia_smi_version(
        "NVIDIA-SMI version  : 570.124.06\n"
        "NVML version        : 570.124.06\n"
        "DRIVER version      : 570.124.06\n"
        "CUDA Version        : 12.8\n"
    )
    assert values["CUDA Version"] == "12.8"


def test_parse_nvidia_listing_and_topology():
    listing = parse_nvidia_smi_listing(fixture("nvidia_smi_L.txt"))
    assert len(listing.gpus) == 4
    assert listing.gpus[0][1] == "NVIDIA H100 80GB HBM3"
    assert listing.gpus[0][2].startswith("GPU-")
    topology = parse_topology(fixture("nvidia_smi_topo.txt"))
    assert topology["GPU0"]["GPU1"] == "NV18"
    assert topology["GPU3"]["GPU3"] == "X"


def test_parse_lspci():
    devices = parse_lspci(fixture("lspci_D.txt"))
    assert len(devices) == 5
    assert sum(device.device_class == "3D controller" for device in devices) == 4
    assert devices[-1].device_class == "Bridge"
    with_ids = parse_lspci("0000:07:00.0 3D controller: NVIDIA Corporation GH100 [10de:2330] (rev a1)")
    assert with_ids[0].vendor_id == "10de"
    assert with_ids[0].device_id == "2330"


def test_parse_proc_and_cpu_memory():
    assert parse_proc_driver_version(fixture("proc_driver_nvidia_version.txt")) == "570.124.06"
    total, available = parse_meminfo(fixture("proc_meminfo.txt"))
    assert total == 1024 * 1024**3
    assert available == 786432000 * 1024
    cpu = parse_lscpu(fixture("lscpu.txt"))
    assert cpu.model == "Intel(R) Xeon(R) Gold 6338 CPU @ 2.00GHz"
    assert cpu.count == 128
    assert cpu.architecture == "x86_64"


def test_parse_df_b1_and_macos_fallback():
    disks = parse_df_b1(fixture("df_B1.txt"))
    assert disks[1].mount == "/var/lib/pai"
    assert disks[1].available_bytes == 5798205850000
    mac_disks = parse_df_k(fixture("df_k_macos.txt"))
    assert mac_disks[0].mount == "/"
    assert mac_disks[1].mount == "/dev"
    assert mac_disks[2].mount == "/System/Volumes/Data"


def test_parse_interfaces():
    interfaces = parse_ip_addr_json(fixture("ip_addr.json"))
    assert {interface.name for interface in interfaces} == {"lo", "eno1", "bond0"}
    assert interfaces[1].state == "up"
    assert "192.168.20.11" in interfaces[1].addresses
    mac = parse_ifconfig(fixture("ifconfig_macos.txt"))
    assert mac[1].name == "en0"
    assert mac[1].mac == "a4:83:e7:12:34:56"
    assert "192.168.100.30" in mac[1].addresses


def test_parse_docker_info_and_version():
    info = parse_docker_info_json(fixture("docker_info.json"))
    assert info.version == "27.5.1"
    assert "nvidia" in info.runtimes
    assert info.default_runtime == "runc"
    text_info = parse_docker_info_text(fixture("docker_info.txt"))
    assert "nvidia" in text_info.runtimes
    assert parse_docker_version_json('{"Server": {"Version": "27.5.1"}}') == "27.5.1"
    assert parse_docker_version_text(fixture("docker_version.txt")) == "27.5.1"
    with pytest.raises(ParseError):
        parse_docker_info_json("not json")


def test_parse_dcgm_and_modules():
    assert parse_dcgmi_discovery(fixture("dcgmi_discovery.txt")) == 4
    assert parse_dcgmi_discovery("No GPUs found.") == 0
    assert parse_systemctl_active("active\n") == "active"
    assert parse_systemctl_active("garbage") == "unknown"
    assert "nvidia" in parse_lsmod(fixture("lsmod.txt"))
    entries = parse_dkms_status(fixture("dkms_status.txt"))
    assert entries[0]["module"] == "nvidia"
    assert entries[0]["state"] == "installed"


def test_parse_dpkg_and_branches():
    packages = installed_packages(parse_dpkg_query(fixture("dpkg_nvidia.txt")))
    assert {package.name for package in packages} == {
        "nvidia-driver-570",
        "nvidia-dkms-570",
        "nvidia-kernel-common-570",
    }
    branches = driver_branches(packages)
    assert list(branches) == ["570"]
    mixed = driver_branches(
        [
            parse_dpkg_query("nvidia-driver-570\t1\tii")[0],
            parse_dpkg_query("nvidia-driver-535\t1\tii")[0],
        ]
    )
    assert set(mixed) == {"535", "570"}


def test_parse_ubuntu_drivers_and_apt_policy():
    recommendation = parse_ubuntu_drivers(fixture("ubuntu_drivers_devices.txt"))
    assert recommendation.recommended == "nvidia-driver-570-server"
    assert "nvidia-driver-570" in recommendation.drivers
    assert parse_apt_cache_policy(fixture("apt_cache_policy_available.txt")) == "1:4.1.1-1"
    assert parse_apt_cache_policy(fixture("apt_cache_policy_none.txt")) is None


def test_parse_misc_version_and_process_helpers():
    assert parse_version_from_text("NVIDIA Container Toolkit CLI version 1.17.8", "version") == "1.17.8"
    assert parse_pgrep_output("123 /usr/bin/dcgm-exporter\n") == ["123 /usr/bin/dcgm-exporter"]
    assert port_is_listening("LISTEN 0 4096 0.0.0.0:9400 0.0.0.0:*", 9400)
    assert not port_is_listening("LISTEN 0 128 0.0.0.0:22", 9400)
    assert select_local_nvidia_image(fixture("docker_images.txt").splitlines()) == (
        "nvidia/cuda:12.4.1-base-ubuntu22.04"
    )
    assert select_local_nvidia_image(["ubuntu:24.04"]) is None
    assert parse_gpu_count_from_container_output(fixture("container_nvidia_smi_L.txt")) == 4
