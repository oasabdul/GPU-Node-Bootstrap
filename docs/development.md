# Development

## Setup

```bash
uv venv
uv pip install -e '.[dev]'
uv run gpu-bootstrap version
uv run gpu-bootstrap report --demo
```

Python 3.11+ and `uv` are required. The dev extra includes pytest, coverage,
ruff, mypy, and type stubs for PyYAML. Optional `psutil` is not needed and is not
assumed by discovery.

## Layout

```text
pyproject.toml          package metadata, console script, tool config
VERSION                 package version (also in pyproject)
src/gpu_node_bootstrap/
  cli/                  Typer command surface, service construction
  domain/               Pydantic models and readiness semantics
  discovery/            probes, parsers, collector
  validation/           checks, engine, doctor
  installation/         apt planner/executor, component planners, logging
  reporting/            text/JSON/Markdown, demo fixture
  platform/             runner, filesystem, distro adapters
tests/unit/             fixture-driven unit and CLI tests
tests/integration/      opt-in real apt/Docker/systemd tests
tests/gpu/              opt-in real NVIDIA hardware tests
tests/fixtures/         realistic command output
tests/snapshots/        deterministic demo report snapshots
examples/               demo script, config, fixtures
deploy/ansible/         fleet playbook and inventory example
docs/                   required documentation set
```

## Workflow

```bash
uv run ruff check .
uv run ruff format .       # then re-run ruff check
uv run mypy src
uv run pytest -m "not integration and not gpu" -q
uv run gpu-bootstrap report --demo
uv build
```

`make check` runs lint, typecheck, tests, and build.

## Rules for code changes

### Command execution

No module outside `platform/runner.py` may import `subprocess` or use
`os.system`. Discovery, installation, and CLI tests use injected runners.

### Filesystem

Use `FileSystem` rather than direct `open`/`Path.write_text` for discovery and
installation. The real adapter performs atomic writes; tests use an in-memory
adapter. This is what makes dry-run safety and backup tests deterministic.

### Parsers

Add pure functions in `discovery/parsing.py`, a fixture under `tests/fixtures/`,
and tests for:

- realistic output;
- missing values such as `[N/A]`;
- malformed output (`ParseError`, not an uncaught exception);
- empty output where appropriate.

Parsers must not perform I/O. Probe code records command status separately, so a
parse failure is attached to the originating probe.

### Checks

Checks live in `validation/checks.py`. A check receives `CheckContext` and
returns `CheckResult` via `make_check`. Requirements:

- stable ID; add it to `docs/checks.md`;
- explicit `message`, `remediation`, `evidence`;
- deliberate `required` and `basis` (`measured` or `derived`);
- no pass claim without evidence;
- missing data is `unknown`, not `ok`;
- optional checks must not make a healthy node `not_ready` unless the
  requirement genuinely blocks inference.

Update `tests/snapshots` only after reviewing the output diff:

```bash
uv run python - <<'PY'
from pathlib import Path
from gpu_node_bootstrap.reporting.demo import build_demo_report
from gpu_node_bootstrap.reporting.text import render_report_text, render_validation_text
from gpu_node_bootstrap.reporting.json_report import render_json
from gpu_node_bootstrap.reporting.markdown import render_markdown
report = build_demo_report()
d = Path("tests/snapshots")
(d / "demo_report.txt").write_text(render_report_text(report))
(d / "demo_validation.txt").write_text(render_validation_text(report))
(d / "demo_report.json").write_text(render_json(report))
(d / "demo_report.md").write_text(render_markdown(report) + "\n")
PY
```

### Installation plans

- Add a `CommandAction`/`FileAction`/custom action; never execute inline.
- Check current state before adding an action.
- Print exact commands in dry-run (the plan renderer handles this).
- Back up before modifying config; validate file contents; prefer restore on
  failure.
- Add tests for dry-run no-op, apply sequence, idempotency, and refusal paths.
- Do not add real host-changing tests to `tests/unit`.

### Distros

Implement `DistroAdapter` and register it in `adapter_for`. Validation should not
change. Installation may additionally need a `PackageManager`; do not assume apt
on a non-Debian distro. Official package names and links are mandatory.

### Documentation

Update the relevant doc for every flag, behavior, config key, or check. Add a
`CHANGELOG.md` entry under `Unreleased`. Keep version `0.1.0` consistent across
`VERSION`, `pyproject.toml`, and `__version__` until a release bump.

## Error and exit-code conventions

- `ConfigurationError`, `UsageError`, `SafetyError` → exit `3`.
- `ComponentUnsupportedError`, `UnsupportedEnvironmentError` → exit `4`.
- `CommandFailedError`, `InstallationError` → exit `1`.
- Validation statuses map through `exit_code_for_status`, with `--strict`.

Do not raise bare exceptions for expected conditions. Commands must print an
actionable message and no traceback unless `PAI_LOG_LEVEL=debug`.

## Dependencies

Runtime: `typer`, `pydantic`, `rich`, `PyYAML`. `rich` is used for the CLI help
experience; rendering is deterministic without terminal color. `psutil` is
optional and not required. Dev: pytest, pytest-cov, ruff, mypy, types-PyYAML.

Generate/update the lock file with `uv lock`; CI uses `uv sync --extra dev
--locked`. Do not pin a package to a version without checking the CI matrix and
Python 3.11 compatibility.

## Release checklist

- [ ] `VERSION` and `pyproject.toml` agree.
- [ ] `CHANGELOG.md` has a dated entry.
- [ ] `uv run ruff check .` passes.
- [ ] `uv run mypy src` passes.
- [ ] `uv run pytest -m "not integration and not gpu" -q` passes.
- [ ] `uv run gpu-bootstrap report --demo` matches snapshots.
- [ ] `uv build` succeeds.
- [ ] Tag `vX.Y.Z` locally only; no remote/push from automation.
- [ ] No credentials or host-specific secrets in fixtures, docs, or examples.