"""Check construction, summaries, readiness evaluation, and exit codes."""

from __future__ import annotations

from collections import Counter
from typing import Any

from gpu_node_bootstrap.domain.models import (
    Basis,
    CheckResult,
    CheckStatus,
    OverallStatus,
    ReadinessReport,
    ReportSummary,
)
from gpu_node_bootstrap.errors import ExitCode


def make_check(
    *,
    check_id: str,
    category: str,
    status: CheckStatus,
    message: str,
    remediation: str | None = None,
    evidence: dict[str, Any] | None = None,
    required: bool = True,
    basis: Basis = "measured",
) -> CheckResult:
    return CheckResult(
        id=check_id,
        category=category,
        status=status,
        message=message,
        remediation=remediation,
        evidence=evidence or {},
        measured=basis == "measured",
        basis=basis,
        required=required,
    )


def summarize(checks: list[CheckResult]) -> ReportSummary:
    counts = Counter(check.status for check in checks)
    basis_counts = Counter(check.basis for check in checks)
    return ReportSummary(
        total=len(checks),
        ok=counts.get("ok", 0),
        warning=counts.get("warning", 0),
        error=counts.get("error", 0),
        unknown=counts.get("unknown", 0),
        required_failures=sum(1 for c in checks if c.required and c.status == "error"),
        required_warnings=sum(1 for c in checks if c.required and c.status == "warning"),
        required_unverified=sum(1 for c in checks if c.required and c.status == "unknown"),
        basis={
            "measured": basis_counts.get("measured", 0),
            "derived": basis_counts.get("derived", 0),
            "estimated": basis_counts.get("estimated", 0),
        },
    )


def determine_overall_status(checks: list[CheckResult]) -> OverallStatus:
    """Compute readiness from required checks, never from the presence of a tool.

    - any required error -> not_ready
    - any required warning -> degraded
    - any required unknown -> unknown
    - optional warnings/errors -> degraded
    - all required checks ok -> ready
    """

    required = [check for check in checks if check.required]
    if any(check.status == "error" for check in required):
        return "not_ready"
    if any(check.status == "warning" for check in required):
        return "degraded"
    if any(check.status == "unknown" for check in required):
        return "unknown"
    if any(check.status in ("warning", "error") for check in checks):
        return "degraded"
    if required and all(check.status == "ok" for check in required):
        return "ready"
    return "unknown"


def exit_code_for_status(status: OverallStatus, *, strict: bool = False) -> int:
    if strict and status in ("degraded", "unknown"):
        return int(ExitCode.FAILED)
    mapping = {
        "ready": int(ExitCode.OK),
        "degraded": int(ExitCode.WARNING),
        "unknown": int(ExitCode.WARNING),
        "not_ready": int(ExitCode.FAILED),
    }
    return mapping[status]


def strict_failure_count(report: ReadinessReport) -> int:
    return sum(
        1 for check in report.checks if check.status == "warning" or (check.required and check.status == "unknown")
    )
