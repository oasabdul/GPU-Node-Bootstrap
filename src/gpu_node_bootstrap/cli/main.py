"""Typer CLI: commands, exit codes, and human/JSON output."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from typing import NoReturn

import typer

# Typer vendors Click and uses exit code 2 for usage errors. The documented
# gpu-bootstrap contract reserves 3 for usage/configuration errors.
for _usage_error in (
    typer._click.exceptions.UsageError,
    typer._click.exceptions.BadParameter,
    typer._click.exceptions.MissingParameter,
    typer._click.exceptions.NoSuchOption,
    typer._click.exceptions.BadOptionUsage,
    typer._click.exceptions.BadArgumentUsage,
):
    _usage_error.exit_code = 3

from gpu_node_bootstrap.cli.runtime import (  # noqa: E402
    CliOptions,
    Runtime,
    create_default_runtime,
    create_runtime,
    options_from_context,
)
from gpu_node_bootstrap.config import (  # noqa: E402
    ConfigurationError,
    config_schema,
    load_config,
    with_threshold_overrides,
)
from gpu_node_bootstrap.domain.models import SCHEMA_VERSION  # noqa: E402
from gpu_node_bootstrap.domain.readiness import exit_code_for_status  # noqa: E402
from gpu_node_bootstrap.errors import ExitCode, GpuBootstrapError  # noqa: E402
from gpu_node_bootstrap.installation import (  # noqa: E402
    ALL_COMPONENTS,
    CONFIGURE_COMPONENTS,
    INSTALL_COMPONENTS,
    InstallationService,
    render_change_outcome,
)
from gpu_node_bootstrap.logging_utils import configure_logging  # noqa: E402
from gpu_node_bootstrap.platform.filesystem import FileSystem, RealFileSystem  # noqa: E402
from gpu_node_bootstrap.reporting.demo import build_demo_report  # noqa: E402
from gpu_node_bootstrap.reporting.json_report import (  # noqa: E402
    render_json,
    render_mapping_json,
)
from gpu_node_bootstrap.reporting.markdown import render_markdown  # noqa: E402
from gpu_node_bootstrap.reporting.text import (  # noqa: E402
    render_check_catalogue_text,
    render_config_validation,
    render_detection_text,
    render_doctor_text,
    render_inspect_text,
    render_report_text,
    render_validation_text,
)
from gpu_node_bootstrap.validation.checks import (  # noqa: E402
    check_catalogue,
    check_categories,
)
from gpu_node_bootstrap.validation.doctor import build_doctor_report  # noqa: E402
from gpu_node_bootstrap.validation.engine import build_readiness_report  # noqa: E402
from gpu_node_bootstrap.version import __version__  # noqa: E402

app = typer.Typer(
    name="gpu-bootstrap",
    help=(
        "Discover, validate, configure, and report NVIDIA GPU node readiness for AI inference.\n\n"
        "Exit codes: 0 success/ready, 1 required check failed, 2 warnings only, "
        "3 usage/configuration error, 4 unsupported environment."
    ),
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode=None,
)
config_app = typer.Typer(help="Validate or inspect gpu-bootstrap configuration.")
app.add_typer(config_app, name="config")


@app.callback()
def _main_callback(
    ctx: typer.Context,
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help=(
            "Primary YAML configuration file (default: GPU_BOOTSTRAP_CONFIG_FILE, "
            "PAI_CONFIG_FILE, or /etc/gpu-bootstrap/config.yaml)."
        ),
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Include redacted raw command output in report evidence."
    ),
    debug: bool = typer.Option(False, "--debug", help="Enable debug logs and raw evidence; implies --verbose."),
) -> None:
    """Global options must appear before the command name."""

    configure_logging(debug=debug, verbose=verbose)
    ctx.obj = CliOptions(config_path=config, verbose=verbose, debug=debug)


def _fail(message: str, code: int = int(ExitCode.USAGE), remediation: str | None = None) -> NoReturn:
    print(f"Error: {message}", file=sys.stderr)
    if remediation:
        print(f"Remediation: {remediation}", file=sys.stderr)
    raise typer.Exit(code)


def _raise_cli_error(exc: GpuBootstrapError) -> NoReturn:
    _fail(
        str(exc),
        exc.exit_code,
        getattr(exc, "remediation", None),
    )


def _get_runtime(ctx: typer.Context) -> Runtime:
    try:
        return create_runtime(options_from_context(ctx.obj))
    except GpuBootstrapError as exc:
        _raise_cli_error(exc)
    except OSError as exc:
        _fail(f"could not initialize runtime: {exc}")


def _write_output(runtime: Runtime, path: str | None, content: str) -> str | None:
    if not path:
        return None
    return _write_output_file(runtime.fs, path, content)


def _write_output_file(fs: FileSystem, path: str | None, content: str) -> str | None:
    if not path:
        return None
    expanded = os.path.expanduser(path)
    try:
        fs.write_text(expanded, content, mode=0o644)
    except OSError as exc:
        _fail(f"cannot write output file {expanded}: {exc}")
    return expanded


def _version_command() -> None:
    print(f"gpu-bootstrap {__version__}")


@app.command("version")
def version() -> None:
    """Print the CLI and package version."""

    _version_command()


@app.command("detect")
def detect(
    ctx: typer.Context,
    json_output: bool = typer.Option(False, "--json", help="Emit stable JSON."),
    output: str | None = typer.Option(None, "--output", help="Also write JSON to FILE."),
) -> None:
    """Discover host, GPU, and software state without changing anything."""

    runtime = _get_runtime(ctx)
    try:
        data = runtime.discover()
    except OSError as exc:
        _fail(f"discovery failed: {exc}")
    node_id, node_id_source = runtime.node_identity(data.hostname)
    result = data.discover_result(node_id, node_id_source)
    json_content = render_json(result)
    written = _write_output(runtime, output, json_content)
    if json_output:
        print(json_content, end="")
    else:
        print(render_detection_text(result), end="")
    if written:
        print(f"Wrote JSON discovery report to {written}", file=sys.stderr)


@app.command("inspect")
def inspect(
    ctx: typer.Context,
    section: str = typer.Option("all", "--section", help="gpu, os, software, or all."),
    json_output: bool = typer.Option(False, "--json", help="Emit stable JSON."),
) -> None:
    """Show detailed host sections from a read-only discovery pass."""

    normalized = section.lower()
    if normalized not in {"gpu", "os", "software", "all"}:
        _fail("--section must be one of gpu, os, software, all")
    runtime = _get_runtime(ctx)
    data = runtime.discover()
    node_id, node_id_source = runtime.node_identity(data.hostname)
    result = data.discover_result(node_id, node_id_source)
    if json_output:
        payload = result.model_dump(mode="json")
        if normalized != "all":
            selected = {"schema_version": SCHEMA_VERSION, "section": normalized}
            for key in ("generated_at", "host", "node_id", "node_id_source"):
                selected[key] = payload[key]
            if normalized == "gpu":
                selected["gpus"] = payload["gpus"]
            elif normalized == "os":
                selected["system"] = payload["system"]
            elif normalized == "software":
                selected["software"] = payload["software"]
            print(render_mapping_json(selected), end="")
        else:
            print(render_json(result), end="")
    else:
        print(render_inspect_text(result, normalized), end="")


@app.command("checks")
def checks(
    json_output: bool = typer.Option(False, "--json", help="Emit stable JSON."),
    category: str | None = typer.Option(
        None,
        "--category",
        help="Only list checks in CATEGORY (for example gpu, driver, or docker).",
    ),
) -> None:
    """List available validation checks without probing the host."""

    normalized = category.strip().lower() if category else None
    known_categories = check_categories()
    if normalized is not None and normalized not in known_categories:
        _fail(
            f"unknown --category {category!r}; choose one of: {', '.join(known_categories)}"
        )
    specs = check_catalogue(normalized)
    if json_output:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "category": normalized,
            "total": len(specs),
            "checks": [spec.model_dump(mode="json") for spec in specs],
        }
        print(render_mapping_json(payload), end="")
    else:
        print(render_check_catalogue_text(specs, category=normalized), end="")


@app.command("validate")
def validate(
    ctx: typer.Context,
    json_output: bool = typer.Option(False, "--json", help="Emit a stable readiness report."),
    strict: bool = typer.Option(False, "--strict", help="Treat warnings and required unverified checks as failures."),
    container: bool = typer.Option(
        False, "--container", help="Explicitly verify GPU visibility inside a local container."
    ),
    container_image: str | None = typer.Option(
        None,
        "--container-image",
        help="Local image containing nvidia-smi; never pulled automatically.",
    ),
    min_free_disk_gb: float | None = typer.Option(
        None, "--min-free-disk-gb", help="Override the disk free-space threshold."
    ),
    min_free_memory_gb: float | None = typer.Option(
        None, "--min-free-memory-gb", help="Override the host memory threshold."
    ),
    max_gpu_temperature_c: float | None = typer.Option(
        None, "--max-gpu-temperature-c", help="Override the GPU temperature threshold."
    ),
) -> None:
    """Run readiness checks and return 0 ready, 1 failed, 2 warnings, 4 unsupported."""

    if container_image and not container:
        _fail("--container-image requires --container")
    runtime = _get_runtime(ctx)
    try:
        config = with_threshold_overrides(
            runtime.config,
            min_free_disk_gb=min_free_disk_gb,
            min_free_memory_gb=min_free_memory_gb,
            max_gpu_temperature_c=max_gpu_temperature_c,
        )
        if config is not runtime.config:
            runtime = runtime.with_config(config)
    except ConfigurationError as exc:
        _fail(str(exc))
    data = runtime.discover(
        container_requested=container,
        container_image=container_image,
    )
    node_id, node_id_source = runtime.node_identity(data.hostname)
    report = build_readiness_report(
        data,
        runtime.config,
        node_id=node_id,
        node_id_source=node_id_source,
        verbose=runtime.verbose,
    )
    if json_output:
        print(render_json(report), end="")
    else:
        print(render_validation_text(report, strict=strict), end="")
    raise typer.Exit(exit_code_for_status(report.overall_status, strict=strict))


@app.command("install")
def install(
    ctx: typer.Context,
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Print exact commands without changing anything (default unless --yes is given).",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Confirm applying changes; without it the command is a dry run."
    ),
    component: str | None = typer.Option(
        None,
        "--component",
        help="driver, toolkit, docker, dcgm, or monitoring; default all except driver.",
    ),
    force: bool = typer.Option(False, "--force", help="Allow backup-and-replace of unrecognised config files."),
    no_restart: bool = typer.Option(False, "--no-restart", help="Do not restart Docker after runtime configuration."),
    log_file: str | None = typer.Option(None, "--log-file", help="Append-only installation log path."),
    print_rollback: bool = typer.Option(
        False, "--print-rollback", help="Print inverse commands where feasible; do not execute."
    ),
) -> None:
    """Install components with apt; dry-run by default, --yes to apply."""

    if component is not None and component not in {"driver", *INSTALL_COMPONENTS}:
        _fail(f"unknown --component {component!r}; choose driver, docker, toolkit, dcgm, monitoring")
    apply = yes and not dry_run
    if not apply and not print_rollback:
        dry_run = True
    runtime = _get_runtime(ctx)
    data = runtime.discover()
    adapter = runtime.adapter(data)
    service = InstallationService(
        runtime.runner,
        runtime.fs,
        runtime.config,
        adapter,
        data,
        is_root=runtime.is_root,
        clock=runtime.clock,
    )
    if print_rollback:
        try:
            print(service.rollback_text("install", component))
        except GpuBootstrapError as exc:
            _raise_cli_error(exc)
        return
    try:
        outcome = service.change(
            "install",
            component,
            dry_run=not apply,
            yes=yes,
            force=force,
            no_restart=no_restart,
            log_file=log_file,
        )
    except GpuBootstrapError as exc:
        _raise_cli_error(exc)
    print(render_change_outcome(outcome), end="")
    raise typer.Exit(outcome.exit_code)


@app.command("configure")
def configure(
    ctx: typer.Context,
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Print exact commands without changing anything (default unless --yes is given).",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Confirm applying changes; without it the command is a dry run."
    ),
    component: str | None = typer.Option(None, "--component", help="runtime, dcgm, or monitoring; default all."),
    force: bool = typer.Option(False, "--force", help="Allow backup-and-replace of invalid Docker configuration."),
    no_restart: bool = typer.Option(False, "--no-restart", help="Do not restart Docker after runtime configuration."),
    log_file: str | None = typer.Option(None, "--log-file", help="Append-only installation log path."),
    print_rollback: bool = typer.Option(
        False, "--print-rollback", help="Print inverse commands where feasible; do not execute."
    ),
    restore_docker_config: str | None = typer.Option(
        None,
        "--restore-docker-config",
        help="Restore daemon.json from a validated backup (requires runtime component).",
    ),
) -> None:
    """Configure Docker runtime, DCGM, or DCGM Exporter; --yes to apply."""

    if component is not None and component not in CONFIGURE_COMPONENTS:
        _fail(f"unknown --component {component!r}; choose runtime, dcgm, monitoring")
    if restore_docker_config and component not in (None, "runtime"):
        _fail("--restore-docker-config is only valid with --component runtime")
    if restore_docker_config:
        component = "runtime"
    apply = yes and not dry_run
    if not apply and not print_rollback:
        dry_run = True
    runtime = _get_runtime(ctx)
    data = runtime.discover()
    adapter = runtime.adapter(data)
    service = InstallationService(
        runtime.runner,
        runtime.fs,
        runtime.config,
        adapter,
        data,
        is_root=runtime.is_root,
        clock=runtime.clock,
    )
    if print_rollback:
        try:
            print(service.rollback_text("configure", component))
        except GpuBootstrapError as exc:
            _raise_cli_error(exc)
        return
    try:
        outcome = service.change(
            "configure",
            component,
            dry_run=not apply,
            yes=yes,
            force=force,
            no_restart=no_restart,
            log_file=log_file,
            restore_docker_config=restore_docker_config,
        )
    except GpuBootstrapError as exc:
        _raise_cli_error(exc)
    print(render_change_outcome(outcome), end="")
    raise typer.Exit(outcome.exit_code)


@app.command("report")
def report(
    ctx: typer.Context,
    json_output: bool = typer.Option(False, "--json", help="Emit a stable readiness report."),
    output: str | None = typer.Option(None, "--output", help="Also write the report to FILE."),
    demo: bool = typer.Option(False, "--demo", help="Render a deterministic fixture without touching the host."),
    format: str = typer.Option("text", "--format", help="text, json, or markdown."),
) -> None:
    """Render a full readiness report from live discovery or the demo fixture."""

    fmt = format.lower()
    if fmt not in {"text", "json", "markdown"}:
        _fail("--format must be text, json, or markdown")
    if json_output:
        if fmt not in {"text", "json"}:
            _fail("--json cannot be combined with --format markdown")
        fmt = "json"
    if demo:
        readiness = build_demo_report()
        if fmt == "json":
            content = render_json(readiness)
        elif fmt == "markdown":
            content = render_markdown(readiness) + "\n"
        else:
            content = render_report_text(readiness)
        written = _write_output_file(RealFileSystem(), output, content)
        print(content, end="")
        if written:
            print(f"Wrote report to {written}", file=sys.stderr)
        return

    runtime = _get_runtime(ctx)
    data = runtime.discover()
    node_id, node_id_source = runtime.node_identity(data.hostname)
    readiness = build_readiness_report(
        data,
        runtime.config,
        node_id=node_id,
        node_id_source=node_id_source,
        verbose=runtime.verbose,
    )
    if fmt == "json":
        content = render_json(readiness)
    elif fmt == "markdown":
        content = render_markdown(readiness) + "\n"
    else:
        content = render_report_text(readiness)
    written = _write_output(runtime, output, content)
    print(content, end="")
    if written:
        print(f"Wrote report to {written}", file=sys.stderr)


@app.command("doctor")
def doctor(
    ctx: typer.Context,
    json_output: bool = typer.Option(False, "--json", help="Emit stable JSON."),
) -> None:
    """Diagnose the tool environment and NVIDIA readiness with recommendations."""

    options = options_from_context(ctx.obj)
    config_error: str | None = None
    try:
        runtime = create_runtime(options)
    except ConfigurationError as exc:
        config_error = str(exc)
        runtime = create_default_runtime(options)
    data = runtime.discover()
    config_path = runtime.loaded.path or options.config_path
    doctor_report = build_doctor_report(
        data=data,
        config=runtime.config,
        fs=runtime.fs,
        config_path=config_path,
        config_source="invalid" if config_error else runtime.loaded.source,
        config_error=config_error,
        is_root=runtime.is_root,
    )
    if json_output:
        print(render_json(doctor_report), end="")
    else:
        print(render_doctor_text(doctor_report), end="")
    raise typer.Exit(exit_code_for_status(doctor_report.overall_status))


@config_app.command("validate")
def config_validate(
    ctx: typer.Context,
    json_output: bool = typer.Option(False, "--json", help="Emit a JSON result."),
) -> None:
    """Validate the YAML configuration without probing the host."""

    options = options_from_context(ctx.obj)
    fs = RealFileSystem()
    try:
        loaded = load_config(options.config_path, fs)
    except ConfigurationError as exc:
        if json_output:
            print(render_mapping_json({"valid": False, "error": str(exc)}), end="")
        else:
            print(
                render_config_validation(
                    valid=False,
                    path=options.config_path,
                    source="invalid",
                    message=str(exc),
                ),
                end="",
            )
        raise typer.Exit(int(ExitCode.USAGE)) from exc
    description = loaded.describe()
    if json_output:
        print(render_mapping_json({"valid": True, **description}), end="")
    else:
        print(
            render_config_validation(
                valid=True,
                path=loaded.path,
                source=loaded.source,
                message=f"apiVersion={loaded.config.apiVersion}, kind={loaded.config.kind}",
            ),
            end="",
        )


@config_app.command("schema")
def config_schema_command(
    ctx: typer.Context,
    output: str | None = typer.Option(None, "--output", help="Write schema JSON to FILE."),
) -> None:
    """Print the JSON Schema derived from the Pydantic configuration model."""

    content = json.dumps(config_schema(), indent=2, ensure_ascii=False) + "\n"
    if output:
        try:
            RealFileSystem().write_text(os.path.expanduser(output), content)
        except OSError as exc:
            _fail(f"cannot write schema file: {exc}")
    print(content, end="")


def main(argv: Sequence[str] | None = None) -> None:
    """Console entry point with deterministic exit-code mapping."""

    try:
        result = app(args=argv, standalone_mode=False)
    except GpuBootstrapError as exc:
        _raise_cli_error(exc)
    except typer.Exit as exc:
        raise SystemExit(exc.exit_code) from None
    except typer._click.exceptions.UsageError as exc:
        print(f"Error: {exc.format_message()}", file=sys.stderr)
        print("Run 'gpu-bootstrap --help' for usage.", file=sys.stderr)
        raise SystemExit(int(ExitCode.USAGE)) from None
    except typer._click.exceptions.ClickException as exc:
        exc.show()
        raise SystemExit(int(ExitCode.USAGE)) from None
    except typer.Abort:
        raise SystemExit(130) from None
    except Exception as exc:
        if os.environ.get("PAI_LOG_LEVEL", "").lower() == "debug":
            raise
        print(f"Error: unexpected failure: {exc}", file=sys.stderr)
        raise SystemExit(int(ExitCode.FAILED)) from None
    if isinstance(result, int):
        raise SystemExit(result)
    raise SystemExit(0)


__all__ = ["ALL_COMPONENTS", "app", "main"]
