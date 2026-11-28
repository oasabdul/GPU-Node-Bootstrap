"""Report snapshots, schema stability, and redaction."""

from __future__ import annotations

import json
from pathlib import Path

from gpu_node_bootstrap.config import default_config
from gpu_node_bootstrap.discovery import collect_discovery
from gpu_node_bootstrap.redaction import redact
from gpu_node_bootstrap.reporting.demo import (
    DEMO_NOW,
    build_demo_data,
    build_demo_report,
)
from gpu_node_bootstrap.reporting.json_report import render_json
from gpu_node_bootstrap.reporting.markdown import render_markdown
from gpu_node_bootstrap.reporting.text import (
    render_detection_text,
    render_report_text,
    render_validation_text,
)
from gpu_node_bootstrap.validation.engine import build_readiness_report
from tests.support import FIXED_NOW, build_no_gpu_host

SNAPSHOTS = Path(__file__).parent.parent / "snapshots"


def test_demo_report_is_ready_and_deterministic():
    first = build_demo_report()
    second = build_demo_report()
    assert first.overall_status == "ready"
    assert first.mode == "demo"
    assert first.generated_at == DEMO_NOW
    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert len(first.gpus) == 4
    assert first.summary.total == 30
    assert first.summary.ok == 30
    assert all(check.id for check in first.checks)


def test_demo_data_contains_no_live_host_paths():
    data = build_demo_data()
    assert data.hostname == "gpu-01"
    assert data.system.cpu_model.startswith("Intel")
    assert data.software.docker.version == "27.5.1"


def test_demo_report_text_snapshot():
    rendered = render_report_text(build_demo_report())
    assert rendered == (SNAPSHOTS / "demo_report.txt").read_text()


def test_demo_validation_text_snapshot():
    rendered = render_validation_text(build_demo_report())
    assert rendered == (SNAPSHOTS / "demo_validation.txt").read_text()


def test_demo_markdown_snapshot():
    rendered = render_markdown(build_demo_report()) + "\n"
    assert rendered == (SNAPSHOTS / "demo_report.md").read_text()


def test_demo_json_snapshot():
    rendered = render_json(build_demo_report())
    assert rendered == (SNAPSHOTS / "demo_report.json").read_text()
    payload = json.loads(rendered)
    assert payload["schema_version"] == "1.0"
    assert payload["generated_at"] == "2026-11-28T00:00:00Z"
    assert payload["mode"] == "demo"
    assert payload["overall_status"] == "ready"
    assert payload["summary"]["total"] == 30
    expected_keys = {
        "schema_version",
        "generated_at",
        "host",
        "node_id",
        "node_id_source",
        "mode",
        "system",
        "gpus",
        "software",
        "overall_status",
        "checks",
        "summary",
    }
    assert set(payload) == expected_keys
    assert all(
        {"id", "status", "message", "required", "evidence", "basis"} <= set(check) for check in payload["checks"]
    )


def test_validation_text_distinguishes_unverified_and_failed():
    runner, fs = build_no_gpu_host()
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="cpu-only")
    report = build_readiness_report(data, default_config(), node_id="cpu-only", node_id_source="hostname")
    rendered = render_validation_text(report, strict=True)
    assert "[FAIL]" in rendered
    assert "UNVERIFIED" in rendered or "[unknown]" in rendered
    assert "Overall     : NOT READY" in rendered
    assert "Strict: " in rendered


def test_detection_text_handles_no_gpu():
    runner, fs = build_no_gpu_host()
    data = collect_discovery(runner, fs, default_config(), now=FIXED_NOW, hostname="cpu-only")
    result = data.discover_result("cpu-only", "hostname")
    rendered = render_detection_text(result)
    assert "No NVIDIA GPUs detected." in rendered
    assert "Probes:" in rendered


def test_redaction_removes_credentials_and_paths():
    text = (
        "Authorization: Bearer abcdefghijklmnop\n"
        "HF_TOKEN=hf_abcdefghijklmnopqrstuvwxyz\n"
        "api_key=sk-verysecretvalue1234\n"
        "/home/alice/.ssh/id_ed25519\n"
    )
    cleaned = redact(text)
    assert "abcdefghijklmnop" not in cleaned
    assert "hf_abcdefghijklmnopqrstuvwxyz" not in cleaned
    assert "sk-verysecretvalue1234" not in cleaned
    assert "/home/alice/.ssh/id_ed25519" not in cleaned
    assert "<redacted>" in cleaned
    assert "<redacted-path>" in cleaned
