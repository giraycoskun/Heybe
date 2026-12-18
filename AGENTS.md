# AGENTS.md

Guidance for coding agents working in this repository.

## Project

Heybe is a Python 3.13 Typer-based personal CLI toolkit. The package uses a
`src/` layout with Hatchling packaging and uv for environment management.
Modules are registered in `src/heybe/core/registry.py`; the full-screen Textual
terminal UI is built from the same Typer command tree as the CLI.

## Commands

```bash
uv sync
uv run heybe --help
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
uv run mkdocs build --strict
uv build
```

Run all five checks before declaring work complete. Use `uv run ruff format .`
to format.

## Architecture rules

- Keep CLI parsing in `modules/*/cli.py`; put business logic in adjacent
  service/model modules that do not import Typer and are callable independently.
- Do not put prompts, Rich rendering, `typer.Exit`, or `sys.exit` in business
  logic. Raise `HeybeError` subclasses from `core/errors.py` and convert them
  with `execute_action` at the CLI boundary.
- Commands take `ctx: typer.Context` first, obtain the runtime with
  `runtime_from_context(ctx)`, and use `new_group(...)` / `HeybeTyper` so global
  options work before and after subcommands. Do not add
  `from __future__ import annotations` to CLI modules; Typer 0.29 needs evaluated
  `Annotated` option annotations.
- Use the shared `ProcessRunner` in `core/process.py` for external commands.
  Never invoke a shell or interpolate user input into shell command strings.
- Parallelize independent work with bounded concurrency through
  `run_bounded_batch` in `core/process.py`, and validate worker counts with
  `validate_concurrency` (`1`-`32`). For user-facing batches, expose
  `--concurrency` / `-j` and a module config setting with `HEYBE_<MODULE>_CONCURRENCY`
  override following the standard precedence. Preserve input order in results,
  keep callbacks and streamed output thread-safe, and keep dependent steps or
  operations that write to the same target serialized. New modules and
  integrations must apply this pattern wherever work items or external calls
  are independent; never spawn unbounded workers.
- Use `core/redaction.py` helpers whenever arguments, errors, output, logs,
  history, or configuration might contain credentials or webhook URLs.
- Keep external tools optional; never auto-install them or run dependency checks
  at import/startup time. Lazily import heavy/optional libraries (for example
  `httpx`, `psutil`, `textual`, Rich renderers) where practical.
- Configuration follows CLI > environment > TOML > defaults precedence. Add new
  settings to `core/config.py`, env overrides there, and documentation/examples.
- History is SQLite via `storage/history.py` with UTC timestamps. Logs are
  sanitized and bounded; retention is configurable.
- Scheduler backends must remain idempotent and manage only Heybe-owned files
  (`heybe-job-*` systemd units, `com.heybe.job.*.plist` launchd agents).
- Business logic and config models must validate untrusted input and raise
  clear, sanitized errors.

## Tests

- Use pytest; invoke the CLI with `typer.testing.CliRunner` through the fixtures
  in `tests/conftest.py`. Those fixtures isolate XDG paths and clear `HEYBE_*`
  variables.
- Use temporary directories (`tmp_path`) for filesystem, scripts, jobs,
  scheduler, and history tests. Use fake executables or mocked transports.
- Never send real Discord notifications, perform network requests, or register
  or activate real systemd/launchd jobs in tests.
- For scheduler CLI tests set `HEYBE_SCHEDULER_BACKEND=systemd|launchd`,
  `HEYBE_SYSTEMD_USER_DIR`, `HEYBE_LAUNCHD_AGENTS_DIR`, and put mocked
  `systemctl`/`launchctl` scripts first on `PATH`.
- For job runner tests use `HEYBE_EXECUTABLE` with a fake executable to observe
  exact arguments and control stdout/stderr/exit/timeout without spawning a
  real Heybe process.
- For parallel workflows, test bounded concurrency (peak active workers),
  deterministic result ordering, invalid worker-count errors, and that work
  sharing a target folder or dependent step remains serialized.
- Prefer extending existing test files; cover JSON validity, exit codes, error
  sanitization, boundary cases, and dry-run behavior.

## Documentation

Docs are built with MkDocs Material (`mkdocs.yml`, `docs/`). Keep `README.md`
short and put command/module details on per-module docs pages (`dev.md`,
`media.md`, `music.md`, `files.md`, `system.md`, `notify.md`, `scripts.md`,
`jobs.md`, `tools.md`, `configuration.md`). Update `CHANGELOG.md` and
`examples/*.toml` when behavior changes; verify with
`uv run mkdocs build --strict`. `docs/adding-a-command.md` is the reference for
adding modules and adapters.

## Publishing

PyPI releases use `.github/workflows/publish.yml` with Trusted Publishing. The
pushed tag (`vX.Y.Z`) must match `project.version` in `pyproject.toml`.
Documentation deploys to GitHub Pages from `main` through
`.github/workflows/docs.yml`. Do not push release tags or publish packages
without explicit approval.
