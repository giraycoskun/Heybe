# Contributing

Heybe favors small, explicit, strongly typed modules and predictable CLI
behavior.

## Setup

```bash
git clone https://github.com/giraycoskun/Heybe.git
cd Heybe
uv sync
```

## Checks

Run all checks before opening or updating a pull request:

```bash
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
uv run mkdocs build --strict
uv build
```

Format code with `uv run ruff format .`.

## Documentation site

Documentation is built with MkDocs Material. Configuration lives in
`mkdocs.yml`, pages in `docs/`, and theme assets in `docs/assets/` and
`docs/stylesheets/`. Keep `README.md` short and put command details on each
module's own docs page.

```bash
uv run mkdocs serve -a 127.0.0.1:8000   # live preview
uv run mkdocs build --strict            # verify build
```

Update the relevant module page, examples, and `CHANGELOG.md` with behavior
changes.

## Conventions

- Python 3.13+, full type annotations, Ruff formatting and `ty` checks.
- Keep Typer parsing in `modules/*/cli.py`; business logic in adjacent service
  modules that do not import Typer. Raise `HeybeError` subclasses and convert at
  the CLI boundary with `execute_action`.
- Commands take `ctx: typer.Context` first and use `runtime_from_context(ctx)`
  and `new_group(...)`. Do not add `from __future__ import annotations` to CLI
  modules; Typer 0.29 needs evaluated `Annotated` metadata.
- Use `ProcessRunner` with explicit argument lists and `shell=False`. Never
  build shell command strings from input.
- Parallelize independent batch work with `run_bounded_batch` and
  `validate_concurrency`; expose `--concurrency` / `-j` and module config/env
  overrides for user-facing batches. Keep result order deterministic, keep
  callbacks and streamed output thread-safe, and serialize work that shares a
  target or depends on earlier steps.
- Redact credentials, webhook URLs and sensitive arguments in errors, logs,
  history and configuration output with `core/redaction.py`.
- Keep heavy imports lazy; avoid network requests or dependency checks during
  startup.
- Scheduler backends must stay idempotent and manage only Heybe-owned files.
- Use Conventional Commit messages and focused changes.

## Publishing

Releases are uploaded to PyPI by `.github/workflows/publish.yml` through PyPI
Trusted Publishing. Configure a pending trusted publisher once on PyPI for
project `heybe`: owner `giraycoskun`, repository `Heybe`, workflow
`publish.yml`, environment `pypi`.

For each release, update the version in `pyproject.toml` and `CHANGELOG.md`,
run the checks, commit and push to `dev`, fast-forward `main`, then push the
matching tag:

```bash
git tag v0.2.0
git push origin v0.2.0
```

The workflow verifies the tag, runs tests, builds the wheel and sdist,
smoke-tests both distributions, and publishes to PyPI.

Documentation is deployed to GitHub Pages by `.github/workflows/docs.yml` on
every push to `main` (and manually via `workflow_dispatch`). The workflow builds
with `mkdocs build --strict`, uploads the Pages artifact, and deploys through
the `github-pages` environment.

## Tests

- Use pytest and the fixtures in `tests/conftest.py`, which isolate XDG paths
  and clear `HEYBE_*` variables.
- Use `tmp_path` for filesystem, scripts, jobs, scheduler and history tests.
- Mock HTTP with `httpx.MockTransport`; inject client factories. Never send real
  notifications or network requests.
- Never register or activate real systemd/launchd jobs. Use temporary paths,
  `HEYBE_SCHEDULER_BACKEND`, fake `systemctl`/`launchctl` scripts and
  `HEYBE_EXECUTABLE`.
- Cover JSON validity, exit codes, dry runs, redaction, missing tools,
  timeouts, special characters and boundary cases.

See [Adding a command](adding-a-command.md) for extension recipes and the
[Architecture](architecture.md) overview. The repository also contains
[CONTRIBUTING.md](https://github.com/giraycoskun/Heybe/blob/main/CONTRIBUTING.md)
and [AGENTS.md](https://github.com/giraycoskun/Heybe/blob/main/AGENTS.md).
