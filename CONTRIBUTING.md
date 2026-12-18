# Contributing to Heybe

Thanks for helping improve Heybe. This project favors small, explicit,
strongly typed modules and a predictable CLI experience.

## Getting started

1. Install Python 3.13 and [uv](https://docs.astral.sh/uv/).
2. Clone the repository and install dependencies:

   ```bash
   git clone https://github.com/giraycoskun/Heybe.git
   cd Heybe
   uv sync
   ```

3. Verify the baseline checks:

   ```bash
   uv run ruff check .
   uv run ruff format --check .
   uv run ty check
   uv run pytest
   uv run mkdocs build --strict
   uv build
   ```

   Preview the documentation site with
   `uv run mkdocs serve -a 127.0.0.1:8000`.

## Workflow

- Create a focused branch from the active development branch.
- Keep changes cohesive and update tests and documentation with behavior
  changes.
- Use Conventional Commit messages (for example `feat(media): add thumbnail
  timestamp validation`, `fix(jobs): redact sensitive arguments in logs`).
- Do not commit generated environments, build artifacts, or `.amp/` workspace
  metadata.
- Do not publish packages, trigger releases, send real notifications, or
  activate real scheduled jobs while developing or testing.

## Code guidelines

- Python 3.13+, full type annotations, `ruff` formatting, and `ty` checks.
- Keep Typer parsing in `modules/*/cli.py`. Business logic belongs in service
  modules, must not import Typer, and must raise `HeybeError` subclasses rather
  than calling `sys.exit` or rendering output.
- CLI command functions take `ctx: typer.Context` first and use
  `runtime_from_context(ctx)`. Register both human and JSON rendering through
  `runtime.output`, and wrap business calls with `execute_action`.
- Do not add `from __future__ import annotations` to CLI modules; Typer 0.29
  needs evaluated `Annotated` metadata to register option names and flags.
- External processes go through `ProcessRunner`: explicit argument lists,
  `shell=False`, timeouts, cancellation, dry-run, structured results, and
  bounded concurrent batches. Never build shell command strings from input.
- Redact credentials, tokens, webhook URLs, and sensitive option values in
  logs, history, errors, and configuration output using `core/redaction.py`.
- Keep heavy imports lazy and avoid network requests or dependency checks during
  CLI startup.
- Add settings to `core/config.py` with validation, environment overrides,
  documentation, and example config updates.
- Scheduler changes must preserve idempotent synchronization and only manage
  Heybe-owned files.

## Testing expectations

- Use pytest and temporary directories; isolate `XDG_*` paths with the fixtures
  in `tests/conftest.py`.
- Mock HTTP with `httpx.MockTransport`; inject transport/client factories rather
  than performing network calls.
- Use fake executables for FFmpeg, FFprobe, spotDL, `systemctl`, `launchctl`,
  and the Heybe executable used by `jobs run`.
- Cover CLI invocation with `CliRunner`, JSON output validity, exit codes,
  dry-run behavior, redaction, argument handling with spaces/special characters,
  missing tools, subprocess failures, timeouts, script registration, job
  validation, scheduler file generation/idempotency, overlap prevention, and
  SQLite history/log retention.
- Write risky boundary cases first: existing outputs, missing inputs,
  unsupported cron expressions, invalid config, empty messages, missing env
  references, and interrupted processes.

## Adding features

- For a new feature module or external tool adapter, follow
  [docs/adding-a-command.md](docs/adding-a-command.md).
- Register new built-in groups in `src/heybe/core/registry.py`; the CLI and
  terminal UI both use that metadata.
- Keep heavy dependencies such as Textual lazily imported outside the command
  path that needs them.
- Add a test file under `tests/` and update `README.md`, `CHANGELOG.md`, and
  relevant docs/examples.

## Publishing

Releases are published to PyPI by `.github/workflows/publish.yml` using PyPI
Trusted Publishing; no API token is stored in GitHub.

One-time PyPI setup: add a pending trusted publisher for project `heybe` with
owner `giraycoskun`, repository `Heybe`, workflow `publish.yml`, and environment
`pypi`.

To publish a release:

1. Update `version` in `pyproject.toml` and `CHANGELOG.md`.
2. Run the full check suite and `uv build --no-sources`.
3. Commit and push the release changes on `dev`.
4. Create and push the matching tag, for example `git tag v0.1.1` and
   `git push origin v0.1.1`.
5. The `Publish` workflow verifies the tag, tests, builds both distributions,
   smoke-tests the wheel and sdist, and uploads to PyPI.

Documentation is deployed to GitHub Pages from `main` by
`.github/workflows/docs.yml`; pushes to `main` publish the generated MkDocs
site.

## Reporting security issues

Do not open a public issue containing a real webhook URL, token, or personal
path. Redact secrets when sharing logs or command output and report sensitive
issues privately to the maintainer.
