"""Optional psutil fallback when native probes are unavailable."""

from __future__ import annotations

import sys
from types import SimpleNamespace

from gpu_node_bootstrap.discovery.probes import ProbeLog
from gpu_node_bootstrap.discovery.system import (
    _probe_disks,
    _probe_interfaces,
    _probe_memory,
)
from tests.support import FakeFileSystem, FakeRunner


def test_psutil_memory_fallback(monkeypatch):
    fake_psutil = SimpleNamespace(
        virtual_memory=lambda: SimpleNamespace(
            total=64 * 1024**3, available=32 * 1024**3
        )
    )
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    runner = FakeRunner(responses={})
    total, available = _probe_memory(
        runner, FakeFileSystem(), ProbeLog(), 1.0, "linux"
    )
    assert total == 64 * 1024**3
    assert available == 32 * 1024**3


def test_psutil_interface_fallback(monkeypatch):
    fake_psutil = SimpleNamespace(
        AF_LINK=17,
        net_if_stats=lambda: {"eth0": SimpleNamespace(isup=True, mtu=1500)},
        net_if_addrs=lambda: {
            "eth0": [
                SimpleNamespace(address="192.0.2.10", family=2),
                SimpleNamespace(address="aa:bb:cc:dd:ee:ff", family=17),
            ]
        },
    )
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    runner = FakeRunner(responses={})
    interfaces = _probe_interfaces(runner, ProbeLog(), 1.0)
    assert [interface.name for interface in interfaces] == ["eth0"]
    assert interfaces[0].state == "up"
    assert "192.0.2.10" in interfaces[0].addresses
    assert interfaces[0].mac == "aa:bb:cc:dd:ee:ff"


def test_psutil_disk_fallback(monkeypatch):
    fake_psutil = SimpleNamespace(
        disk_partitions=lambda all=False: [
            SimpleNamespace(device="/dev/sda1", mountpoint="/", fstype="ext4")
        ],
        disk_usage=lambda mountpoint: SimpleNamespace(
            total=100 * 1024**3,
            used=40 * 1024**3,
            free=60 * 1024**3,
            percent=40.0,
        ),
    )
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    runner = FakeRunner(responses={})
    disks = _probe_disks(runner, ProbeLog(), 1.0)
    assert len(disks) == 1
    assert disks[0].mount == "/"
    assert disks[0].available_bytes == 60 * 1024**3