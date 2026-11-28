"""PackageManager protocol and apt read-only preflight."""

from __future__ import annotations

from gpu_node_bootstrap.installation.apt import (
    AptPackageManager,
    NoopPackageManager,
    all_installed,
    apt_install_action,
    apt_update_action,
    missing_packages,
)
from tests.support import FakeRunner, command, fixture, result


def test_apt_package_manager_installed_queries():
    runner = FakeRunner(
        responses={
            ("dpkg-query", "-W", "-f=${db:Status-Abbrev}", "docker-ce"): command("ii \n"),
            ("dpkg-query", "-W", "-f=${db:Status-Abbrev}", "docker.io"): result(
                "", returncode=1
            ),
            ("dpkg-query", "-W", "-f=${db:Status-Abbrev}", "docker-ce-cli"): command("rc \n"),
        }
    )
    manager = AptPackageManager(runner)
    assert manager.is_installed("docker-ce") is True
    assert manager.is_installed("docker.io") is False
    assert manager.is_installed("docker-ce-cli") is False


def test_apt_package_manager_missing_dpkg_is_unknown():
    manager = AptPackageManager(FakeRunner(responses={}))
    assert manager.is_installed("docker-ce") is None


def test_apt_candidate_query():
    runner = FakeRunner(
        responses={
            ("apt-cache", "policy", "datacenter-gpu-manager-4-cuda12"): command(
                fixture("apt_cache_policy_available.txt")
            ),
            ("apt-cache", "policy", "datacenter-gpu-manager-exporter"): command(
                fixture("apt_cache_policy_none.txt")
            ),
        }
    )
    manager = AptPackageManager(runner)
    assert manager.candidate_version("datacenter-gpu-manager-4-cuda12") == "1:4.1.1-1"
    assert manager.candidate_version("datacenter-gpu-manager-exporter") is None


def test_noop_and_package_helpers():
    manager = NoopPackageManager(
        installed={"docker-ce"},
        candidates={"docker-ce": "1.0"},
    )
    assert missing_packages(manager, ["docker-ce", "docker-ce-cli"]) == ["docker-ce-cli"]
    assert all_installed(manager, ["docker-ce"]) is True
    assert manager.candidate_version("docker-ce") == "1.0"
    manager.install("docker-ce-cli")
    assert manager.is_installed("docker-ce-cli") is True


def test_apt_plan_commands_are_explicit_and_noninteractive():
    update = apt_update_action()
    assert update.argv == ("apt-get", "update")
    assert update.env["DEBIAN_FRONTEND"] == "noninteractive"
    install = apt_install_action(["docker-ce"], "install docker", recommends=True)
    assert install.argv == (
        "apt-get",
        "install",
        "--yes",
        "--install-recommends",
        "docker-ce",
    )
    default = apt_install_action(["nvidia-container-toolkit"], "install toolkit")
    assert "--no-install-recommends" in default.argv