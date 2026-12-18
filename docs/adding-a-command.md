# Adding a command or adapter

Heybe is built so a new feature module is a small package plus one registry
entry. The CLI and interactive menu both read from the registered Typer app, so
no other core files need changes.

## Add a feature module

Assume you want to add a `weather` module with a `current` command.

### 1. Create the module package

```text
src/heybe/modules/weather/
    __init__.py
    service.py
    cli.py
```

`service.py` holds pure business logic, typed data, and validation. It must not
import Typer, print output, prompt, or call `sys.exit`. Raise errors from
`heybe.core.errors` (`UsageError`, `NotFoundError`, `ConfigurationError`, etc.)
so the CLI can render them consistently and choose an exit code.

```python
# src/heybe/modules/weather/service.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from heybe.core.errors import UsageError
from heybe.core.process import ProcessRunner


@dataclass(frozen=True)
class WeatherReport:
    city: str
    temperature_c: float

    def to_dict(self) -> dict[str, Any]:
        return {"city": self.city, "temperature_c": self.temperature_c}


def fetch_weather(city: str, *, runner: ProcessRunner) -> WeatherReport:
    cleaned = city.strip()
    if not cleaned:
        raise UsageError("City must not be empty.")
    # Validate inputs, call adapters/process runner, return structured data.
    return WeatherReport(city=cleaned, temperature_c=21.5)
```

`cli.py` defines the Typer group with `new_group`. Commands:

- take `ctx: typer.Context` first;
- get the invocation runtime with `runtime_from_context(ctx)`;
- run business logic inside `execute_action(runtime, action)`;
- render human output with Rich via `runtime.output.render(...)`/`line(...)`/
  `success(...)`, and emit a JSON-serializable payload with
  `runtime.output.emit_json(...)` when `runtime.json_output` is true;
- avoid `from __future__ import annotations` (Typer 0.29 needs evaluated
  `Annotated` metadata for option names/flags).

```python
# src/heybe/modules/weather/cli.py
from typing import Annotated, Any

import typer

from heybe.core.typer_utils import execute_action, new_group, runtime_from_context
from heybe.modules.weather.service import WeatherReport, fetch_weather


def _create_app() -> typer.Typer:
    app = new_group("weather", "Read local weather reports.")

    @app.command("current")
    def weather_current(
        ctx: typer.Context,
        city: Annotated[str, typer.Argument(help="City name.")],
        units: Annotated[
            str,
            typer.Option("--units", help="Display units: metric or imperial."),
        ] = "metric",
    ) -> None:
        """Show the current weather for CITY."""

        runtime = runtime_from_context(ctx)

        def action() -> WeatherReport:
            return fetch_weather(city, runner=runtime.processes)

        report = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(report.to_dict())
        else:
            runtime.output.line(f"{report.city}: {report.temperature_c} °C")

    return app


def create_app() -> typer.Typer:
    return _create_app()
```

For nested command groups, create another app with `new_group(...)` and attach
it with `app.add_typer(subtitles_app, name="subtitles")` (see
`src/heybe/modules/media/cli.py`). Use `context_settings={"allow_extra_args":
True, "ignore_unknown_options": True}` plus a variadic argument to forward
arbitrary arguments after `--` (see `src/heybe/modules/scripts/cli.py`).

For commands that mutate files or call remote services, accept `runtime.dry_run`
in the business function or validate/preview before acting, so `--dry-run` has
no side effects. Use `runtime.config` for validated settings, `runtime.env` for
environment variables/secrets, and `runtime.paths` for XDG paths.

### 2. Export the factory

```python
# src/heybe/modules/weather/__init__.py
"""Heybe weather module."""

from heybe.modules.weather.cli import create_app

__all__ = ["create_app"]
```

### 3. Register the group

Add a `ModuleSpec` to `MODULES` in `src/heybe/core/registry.py`:

```python
(
    ModuleSpec(
        name="weather",
        summary="Read local weather reports.",
        module="heybe.modules.weather",
    ),
)
```

The CLI command tree and the interactive menu both use this registry. Global
options before and after commands are added automatically by `HeybeTyper` and
`new_group`.

### 4. Add configuration only if needed

If the module needs settings, extend the Pydantic models in
`src/heybe/core/config.py`, add fields and validation constraints, and add
environment overrides in `_ENV_OVERRIDES` following the existing naming
convention (`HEYBE_<SECTION>_<FIELD>`). Update the default config template,
`examples/config.toml`, and `docs/configuration.md`.

### 5. Write tests

Create `tests/test_weather.py`. Use the `invoke` fixture from
`tests/conftest.py` for CLI tests; it isolates XDG paths and clears `HEYBE_*`
variables. Mock external commands with fake executables or use business-level
tests with injected objects. Cover:

- human and `--json` output (valid JSON, no ANSI);
- validation errors and exit codes;
- dry-run behavior when the command performs side effects;
- missing external tools;
- argument handling with spaces and special characters;
- redaction of any secrets in output/errors.

### 6. Document it

Update `README.md`, `CHANGELOG.md`, and add or update docs/examples. Run all
checks:

```bash
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
uv build
```

## Add an external tool adapter

External tools are optional and discovered only when a command needs them.
Adapters live in `src/heybe/integrations/` and inherit `BinaryToolAdapter` from
`integrations/base.py`, which provides discovery, `require()`, version
inspection, and `ToolInspection`.

Example adapter:

```python
# src/heybe/integrations/jq.py
"""jq adapter."""

from __future__ import annotations

from typing import Any

from heybe.core.errors import ExternalCommandError
from heybe.integrations.base import BinaryToolAdapter

JQ_INSTALL_HINT = "Install jq with your system package manager."


class JQAdapter(BinaryToolAdapter):
    name = "jq"
    description = "Command-line JSON processor."
    install_hint = JQ_INSTALL_HINT
    version_args = ("--version",)

    def run_filter(self, filter_expression: str, input_text: str) -> str:
        executable = self.require()
        result = self.runner.run(
            [executable, filter_expression],
            stdin_text=input_text,
            timeout=self.timeout,
            check=True,
        )
        return result.stdout

    def inspect(self) -> Any:
        return super().inspect()
```

Add operation methods to the adapter (keeping shell-free argument lists and
using `self.runner.run`) rather than embedding subprocess calls in CLI code.
Then:

1. Register the adapter name in `TOOL_NAMES` and `build_adapters` in
   `src/heybe/modules/tools/service.py` so `tools list` and `tools doctor` see
   it. Add a dedicated `tools <name>` inspection command if users need direct
   version/help output.
2. If users should be able to override the binary path, add a field to
   `ToolsSettings` in `core/config.py`, an `HEYBE_TOOLS_<NAME>` override,
   docs, and `examples/config.toml`.
3. Add tests with a fake executable script (version, success, failure, missing
   binary, path override, and arguments with special characters).
4. Document the tool and update `CHANGELOG.md`.

Never install external tools automatically, and keep adapters limited to the
supported operations. For example, the spotDL adapter intentionally exposes
only local version/help inspection and no music retrieval.

## Add a notification provider

Implement a class matching `NotificationProvider` from
`integrations/notifications.py` (a `name` attribute and `send(message) ->
DeliveryResult`). Accept a `client_factory` for testability, read credentials
from environment variables, apply configured timeouts, handle HTTP status codes
clearly, and never include webhook URLs or tokens in raised error messages.
Register it in `build_provider` in `modules/notify/service.py` and add a
provider-specific Typer command under `modules/notify/cli.py` following
`notify discord`. Tests must use a mocked transport or fake provider and must
never send real notifications.

## Add a config setting

1. Add a Pydantic field with validation to the relevant section model in
   `core/config.py`.
2. Add an environment override entry in `_ENV_OVERRIDES`.
3. Update `DEFAULT_CONFIG_TOML`, `examples/config.toml`, and
   `docs/configuration.md`.
4. When a CLI option overrides the setting, resolve it as
   `cli_value if cli_value is not None else runtime.config.section.field` so
   the order CLI > environment > TOML > default is preserved.
5. Test all four precedence levels.

## Checklist

- [ ] Business logic is Typer-free and independently callable.
- [ ] Commands accept `ctx: typer.Context` first and use `execute_action`.
- [ ] Human and JSON output both work; JSON has no ANSI/progress/prompts.
- [ ] `--dry-run`, `--no-input`, and `--config` behave sensibly.
- [ ] External commands use `ProcessRunner` with `shell=False`.
- [ ] Secrets and sensitive arguments are redacted from errors, logs, history,
      and config output.
- [ ] Tests cover success, failure, validation, missing dependencies, and edge
      cases; no real network/scheduler/notification side effects.
- [ ] README/docs/examples/CHANGELOG updated.
- [ ] `ruff check`, `ruff format --check`, `ty check`, `pytest`, and `uv build`
      pass.
