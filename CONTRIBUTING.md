# Contributing to gpu-node-bootstrap

Thank you for improving the project. This repository is part of the private AI
infrastructure collection; it is independently adoptable and must remain safe
to run on production GPU servers.

## Ground rules

- Do not add real credentials, tokens, private keys, or production host names.
- Do not add code that changes a host during discovery, validation, reporting,
  or tests. Only an explicit `install`/`configure` apply with `--yes` may change
  state.
- Do not call `subprocess`, `os.system`, `shutil`, or network APIs directly in
  discovery, validation, or installation code. Use the injectable ports:
  `CommandRunner`, `FileSystem`, `PackageManager`, and `DistroAdapter`.
- Do not invent package names, repository URLs, service names, or image tags.
  Cite the official documentation in the code or docs.
- Keep the default test suite hardware-free. Mark hardware tests `gpu` and
  disposable-host tests `integration`.
- Do not describe software isolation as physical isolation or claim a GPU is
  inference-ready without evidence.

## Development setup

Python 3.11 or newer and `uv` are required.

```bash
cd gpu-node-bootstrap
uv venv
uv pip install -e '.[dev]'
uv run gpu-bootstrap version
uv run gpu-bootstrap report --demo
```

Useful targets:

```bash
make lint
make typecheck
make test
make demo
make check
```

Optional local hooks run the same Ruff checks before each commit:

```bash
uvx pre-commit install
uvx pre-commit run --all-files
```

The hook configuration pins `ruff-check --fix` and `ruff-format`; CI still runs
`ruff check .` without autofixes, so run `make lint` before pushing.

## Code style

- `ruff` is the formatter and linter; `mypy src` must pass.
- Keep the layering described in `docs/architecture.md`. Validation code must
  not import Typer or call commands.
- Build command plans through `installation/plan.py`; do not execute apt,
  systemctl, or Docker mutations inline.
- Prefer small pure parsers in `discovery/parsing.py` for new command output.
- Every parser must have a fixture in `tests/fixtures/` and a unit test.
- Every check must include `id`, `category`, `status`, `message`, `remediation`
  where useful, and `evidence`. Required checks need a clear rationale.
- Unknown or unavailable data is `unknown`, never a fabricated `ok`.
- Redact raw output with `gpu_node_bootstrap.redaction.redact` before it enters
  evidence or logs.
- Keep user-facing errors actionable; never leak secrets or stack traces by
  default.

## Adding a parser and probe

1. Add realistic command output under `tests/fixtures/`.
2. Write a pure parser. Raise `ParseError` for untrustworthy data; do not throw
   hardware failures into the user's lap.
3. Record the command via `ProbeLog.run` with a stable probe ID and timeout.
4. Convert failures into `ProbeInfo`/`unknown`/`error` states and test both the
   happy path and malformed/missing cases.
5. Include a concise evidence summary. Raw output stays out of public JSON
   unless verbose and redacted.

## Adding a check

1. Add a function in `validation/checks.py` that receives `CheckContext`.
2. Use `make_check`; mark `required` and `basis` deliberately.
3. Add it to `CHECKS` and document it in `docs/checks.md`.
4. Update the demo fixture if a healthy demo node should pass it.
5. Add tests for `ok`, warning/error, and unavailable evidence paths.
6. Regenerate snapshots only after reviewing the diff.

## Adding a distro

Implement `DistroAdapter` in `platform/distro.py` and register it in
`adapter_for`. Validation must continue to depend only on the protocol. Add
adapter tests and document supported install paths. Do not broaden package
names or repositories without official documentation.

## Installation changes

- Model every mutation as an action in `InstallationPlan`; dry-run must print
  the exact command or file operation.
- Check idempotency before every action: package state, repo/key content,
  service state, Docker config, log path.
- Destructive operations require `--yes` and root; unrecognised config requires
  `--force` plus a backup.
- Backups must be validated and restorable. Failure paths must restore or fail
  closed.
- Append status to the installation log with timestamps and return codes.
- Tests must assert `--dry-run` makes no changes, `--yes` refusal behavior,
  command sequences, idempotency, and backup/restore.

## Tests and CI

Default suite:

```bash
uv run ruff check .
uv run mypy src
uv run pytest -m "not integration and not gpu" -q
```

Not all tests need to exercise real hardware; none of the default tests may
execute apt, Docker, systemctl, or other host-changing commands. CI runs Python
3.11, 3.12, and 3.13, builds the package, and runs the demo.

## Documentation and changelog

- Update the relevant file under `docs/` for behavior, flags, configuration, or
  security changes.
- Add an entry under `CHANGELOG.md` → `Unreleased`.
- Keep `README.md`, `VERSION`, and `pyproject.toml` versions in sync.
- Tag releases `vX.Y.Z` only after tests pass. This repository does not create a
  remote or push from automation.

## Commit and review

- Keep commits focused and explain the safety impact in the message.
- Do not modify other repositories or global Git configuration.
- A reviewer must be able to verify every command in a dry-run plan and every
  check from its evidence.

## Licence

By contributing, you agree that your contributions are licensed under the
Apache License 2.0 (see `LICENSE`).