"""Markdown renderer for readiness reports."""

from __future__ import annotations

from gpu_node_bootstrap.domain.models import ReadinessReport
from gpu_node_bootstrap.reporting.text import OVERALL_LABELS, _gib


def _escape(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def render_markdown(report: ReadinessReport) -> str:
    lines = [
        "# GPU Node Readiness Report",
        "",
        f"- **Overall:** `{OVERALL_LABELS[report.overall_status]}`",
        f"- **Host:** `{report.host}`",
        f"- **Node ID:** `{report.node_id}` ({report.node_id_source})",
        f"- **Generated:** `{report.generated_at.isoformat(timespec='seconds')}`",
        f"- **Mode:** `{report.mode}`",
        "",
        "## System",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| OS | {_escape(report.system.distro)} {_escape(report.system.version or '')} |",
        f"| Kernel | {_escape(report.system.kernel or 'unknown')} |",
        f"| Architecture | {_escape(report.system.architecture or 'unknown')} |",
        f"| CPU | {_escape(report.system.cpu_model or 'unknown')} |",
        f"| Memory | {_gib(report.system.memory_bytes)} |",
        "",
        "## GPUs",
        "",
    ]
    if report.gpus:
        lines.extend(
            [
                "| # | Name | Memory | Compute | Temperature | Power | UUID |",
                "|---|---|---|---|---|---|---|",
            ]
        )
        for gpu in report.gpus:
            power = f"{gpu.power_draw_w:.0f}W" if gpu.power_draw_w is not None else "unknown"
            temperature = f"{gpu.temperature_c:.0f}C" if gpu.temperature_c is not None else "unknown"
            lines.append(
                f"| {gpu.index} | {_escape(gpu.name)} | {_gib(gpu.memory_total_bytes)} | "
                f"{_escape(gpu.compute_capability or '')} | {temperature} | {power} | "
                f"`{_escape(gpu.uuid or 'unknown')}` |"
            )
    else:
        lines.append("No NVIDIA GPUs detected.")
    lines.extend(
        [
            "",
            "## Checks",
            "",
            "| Status | Required | Check | Message |",
            "|---|---|---|---|",
        ]
    )
    for check in report.checks:
        lines.append(
            f"| `{check.status}` | {'yes' if check.required else 'no'} | `{check.id}` | {_escape(check.message)} |"
        )
    summary = report.summary
    lines.extend(
        [
            "",
            "## Summary",
            "",
            (
                f"- {summary.total} checks: {summary.ok} ok, {summary.warning} warning, "
                f"{summary.error} error, {summary.unknown} unknown"
            ),
            f"- Required failures: {summary.required_failures}",
            (
                f"- Basis: {summary.basis.get('measured', 0)} measured, "
                f"{summary.basis.get('derived', 0)} derived, "
                f"{summary.basis.get('estimated', 0)} estimated"
            ),
        ]
    )
    return "\n".join(lines)
