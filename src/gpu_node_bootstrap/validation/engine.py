"""Validation engine: run every check and build the readiness report."""

from __future__ import annotations

from dataclasses import dataclass

from gpu_node_bootstrap.config import GpuBootstrapConfig
from gpu_node_bootstrap.domain.models import (
    CheckResult,
    DiscoveryData,
    NodeIdSource,
    OverallStatus,
    ReadinessReport,
    ReportMode,
    ReportSummary,
)
from gpu_node_bootstrap.domain.readiness import determine_overall_status, summarize
from gpu_node_bootstrap.validation.checks import (
    CheckContext,
    build_context,
    run_checks,
)


@dataclass(frozen=True)
class ValidationOutcome:
    checks: list[CheckResult]
    overall_status: OverallStatus
    summary: ReportSummary


def evaluate(
    data: DiscoveryData,
    config: GpuBootstrapConfig,
    *,
    verbose: bool = False,
) -> ValidationOutcome:
    context = build_context(data, config, verbose=verbose)
    checks = run_checks(context)
    return ValidationOutcome(
        checks=checks,
        overall_status=determine_overall_status(checks),
        summary=summarize(checks),
    )


def build_readiness_report(
    data: DiscoveryData,
    config: GpuBootstrapConfig,
    *,
    node_id: str,
    node_id_source: NodeIdSource,
    mode: ReportMode = "live",
    verbose: bool = False,
) -> ReadinessReport:
    outcome = evaluate(data, config, verbose=verbose)
    return ReadinessReport(
        generated_at=data.generated_at,
        host=data.hostname,
        node_id=node_id,
        node_id_source=node_id_source,
        mode=mode,
        system=data.system,
        gpus=data.gpus,
        software=data.software,
        overall_status=outcome.overall_status,
        checks=outcome.checks,
        summary=outcome.summary,
    )


__all__ = [
    "CheckContext",
    "ValidationOutcome",
    "build_context",
    "build_readiness_report",
    "evaluate",
]
