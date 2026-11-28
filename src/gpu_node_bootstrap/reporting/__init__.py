"""Report renderers."""

from gpu_node_bootstrap.reporting.demo import build_demo_data, build_demo_report
from gpu_node_bootstrap.reporting.json_report import render_json, render_mapping_json
from gpu_node_bootstrap.reporting.markdown import render_markdown
from gpu_node_bootstrap.reporting.text import (
    render_detection_text,
    render_doctor_text,
    render_inspect_text,
    render_report_text,
    render_validation_text,
)

__all__ = [
    "build_demo_data",
    "build_demo_report",
    "render_detection_text",
    "render_doctor_text",
    "render_inspect_text",
    "render_json",
    "render_mapping_json",
    "render_markdown",
    "render_report_text",
    "render_validation_text",
]
