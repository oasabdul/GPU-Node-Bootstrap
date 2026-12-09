<!--
Keep pull requests focused. Read CONTRIBUTING.md before submitting.
Remove this comment and any sections that do not apply.
-->

## Summary

<!-- What changed, and why is it needed? -->

## Type of change

- [ ] Bug fix
- [ ] New feature or check
- [ ] Parser, probe, or distro adapter
- [ ] Installation/configuration safety change
- [ ] Documentation or developer experience
- [ ] Test-only change
- [ ] Refactor with no behavior change

## Safety impact

<!--
Describe any change to host state, privileges, package repositories, network
calls, output schema, or supported platforms. Write "None" for read-only changes.
-->

- [ ] Read-only commands remain read-only.
- [ ] Any mutation is planned through `InstallationPlan`, is idempotent, and has a dry-run path.
- [ ] Destructive or unrecognised configuration changes require `--yes`/`--force` and a backup.
- [ ] No credentials, tokens, private keys, or real production host names were added.
- [ ] Raw command output is redacted before entering evidence or logs.
- [ ] Unavailable or contradictory data is reported as `unknown`/`error`, not fabricated as `ok`.

## Verification

<!-- Paste exact commands and results. Hardware-dependent checks should be marked. -->

```bash
uv run ruff check .
uv run mypy src
uv run pytest -m "not integration and not gpu" -q
```

- [ ] Default tests pass without a GPU and without host-changing commands.
- [ ] New parsers have fixtures under `tests/fixtures/`.
- [ ] New checks have `ok`, warning/error, and unavailable-evidence tests.
- [ ] Snapshots were reviewed before regeneration, if applicable.
- [ ] `integration`/`gpu` tests were run only on disposable or dedicated hosts, if applicable.

## Documentation and compatibility

- [ ] Behavior, flags, configuration, checks, or safety notes are documented under `docs/`.
- [ ] `CHANGELOG.md` has an `Unreleased` entry for code or test changes.
- [ ] JSON output remains backward compatible, or the schema version change is explained.
- [ ] `README.md`, `VERSION`, and `pyproject.toml` remain consistent if the release version changed.

## Related issues

<!-- Link issues with "Closes #123" when appropriate. -->
