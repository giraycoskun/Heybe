# Adding a command or adapter

## Add a feature module

Create a package under `src/heybe/modules/`:

```text
src/heybe/modules/weather/
  __init__.py
  service.py
  cli.py
```

### 1. Business logic

Keep pure logic, validation and typed data in `service.py`. It must not import
Typer, print output, prompt or exit. Raise errors from `core/errors.py`.

```python
# src/heybe/modules/weather/service.py
from dataclasses import dataclass
from heybe.core.errors import UsageError


@dataclass(frozen=True)
class Report:
    city: str
    temperature_c: float

    def to_dict(self) -> dict[str, object]:
        return {"city": self.city, "temperature_c": self.temperature_c}


def current(city: str) -> Report:
    cleaned = city.strip()
    if not cleaned:
        raise UsageError("City must not be empty.")
    return Report(city=cleaned, temperature_c=21.5)
```

### 2. CLI definitions

Use `new_group`; commands take `ctx: typer.Context` first, get the runtime with
`runtime_from_context`, and wrap business calls in `execute_action`. Do not add
`from __future__ import annotations` to CLI modules; Typer needs evaluated
`Annotated` option metadata.

```python
# src/heybe/modules/weather/cli.py
from typing import Annotated
import typer

from heybe.core.typer_utils import execute_action, new_group, runtime_from_context
from heybe.modules.weather.service import Report, current


def _create_app() -> typer.Typer:
    app = new_group("weather", "Read local weather reports.")

    @app.command("current")
    def weather_current(
        ctx: typer.Context,
        city: Annotated[str, typer.Argument(help="City name.")],
    ) -> None:
        """Show the current weather for CITY."""
        runtime = runtime_from_context(ctx)

        def action() -> Report:
            return current(city)

        report = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(report.to_dict())
        else:
            runtime.output.line(f"{report.city}: {report.temperature_c} °C")

    return app


def create_app() -> typer.Typer:
    return _create_app()
```

For nested groups, create another `new_group(...)` and attach it with
`app.add_typer(subtitles_app, name="subtitles")` as in `modules/media/cli.py`.

### 3. Export and register

```python
# src/heybe/modules/weather/__init__.py
from heybe.modules.weather.cli import create_app

__all__ = ["create_app"]
```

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

The CLI and terminal UI both pick it up automatically.

### 4. Rules of thumb

- Accept `runtime.dry_run` in side-effecting actions and preview without changes.
- Read validated settings from `runtime.config`, secrets from `runtime.env`, and
  a shared `ProcessRunner` via `runtime.processes`.
- Add settings to `core/config.py`, `_ENV_OVERRIDES`, `examples/config.toml` and
  [Configuration](configuration.md) when needed.
- For independent work items or external calls, use `run_bounded_batch` with a
  validated bounded worker count, expose `--concurrency` / `-j` and a config/env
  override when user-facing, preserve result order, and keep shared-target or
  dependent work sequential. See the parallelization rule in `AGENTS.md`.
- Cover success, failure, JSON, dry-run, validation and redaction in
  `tests/test_<module>.py`.

## Add an external tool adapter

Adapters live in `src/heybe/integrations/` and inherit `BinaryToolAdapter`,
which provides discovery, `require()`, version inspection and `ToolInspection`.

```python
# src/heybe/integrations/jq.py
from heybe.integrations.base import BinaryToolAdapter


class JQAdapter(BinaryToolAdapter):
    name = "jq"
    description = "Command-line JSON processor."
    install_hint = "Install jq with your system package manager."
    version_args = ("--version",)

    def run_filter(self, expression: str, input_text: str) -> str:
        executable = self.require()
        result = self.runner.run(
            [executable, expression],
            stdin_text=input_text,
            timeout=self.timeout,
            check=True,
        )
        return result.stdout
```

1. Register the adapter in `TOOL_NAMES` and `build_adapters` in
   `modules/tools/service.py` (and add a `tools <name>` inspection command if
   useful).
2. Add an optional path field to `ToolsSettings`, an `HEYBE_TOOLS_<NAME>`
   override, docs and an example config entry if users should override it.
3. Keep external tools optional: never install them or check dependencies at
   import time. Use explicit argument lists through `self.runner.run`.
4. Test with a fake executable: version, success, failure, missing binary, path
   override and arguments with spaces/special characters.

## Add a notification provider

Implement `NotificationProvider` from `integrations/notifications.py`: expose
`name` and `send(message) -> DeliveryResult`. Accept an injectable client
factory for tests, read configuration from environment/settings, apply
timeouts, map HTTP errors clearly, and never include webhook URLs, topics, or
tokens in errors.
Register it in `build_provider` in `modules/notify/service.py`, include it in
provider status, and add a provider command under `modules/notify/cli.py`.
Long-running commands can wrap their action in `task_notification` from
`core/typer_utils.py` to send an optional completion alert. Tests must mock
transports and must never send real notifications.

## Checklist

- [ ] Business logic is Typer-free; CLI uses `ctx`, `execute_action`, `new_group`.
- [ ] Human and JSON output both work; JSON has no ANSI, progress or prompts.
- [ ] `--dry-run`, `--no-input`, `--config` behave sensibly.
- [ ] Subprocesses use `ProcessRunner` with `shell=False`.
- [ ] Independent batch work uses bounded `run_bounded_batch` with
  `validate_concurrency`, user-facing concurrency controls, deterministic order,
  and serialized shared-target work.
- [ ] Secrets and sensitive args are redacted in errors, logs, history and config.
- [ ] Tests cover boundaries, failures and redaction without real side effects.
- [ ] Added a dedicated docs page, linked it from `docs/index.md` and `README.md`, and updated `CHANGELOG.md` and examples.
- [ ] `ruff check`, `ruff format --check`, `ty check`, `pytest`, `mkdocs build --strict` and `uv build` pass.
