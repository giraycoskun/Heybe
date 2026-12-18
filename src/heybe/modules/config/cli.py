"""CLI definitions for configuration management."""

import json
from pathlib import Path
from typing import Annotated

import typer

from heybe.core.config import DEFAULT_CONFIG_TOML
from heybe.core.runtime import Runtime
from heybe.core.typer_utils import execute_action, new_group, runtime_from_context
from heybe.modules.config.service import (
    ConfigChange,
    edit_config,
    init_config_files,
    set_config_value,
    show_config,
    unset_config_value,
    validate_config,
)


def _format_config_value(value: object) -> str:
    if value is None:
        return "unset"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _render_configuration(runtime: Runtime, toml_text: str) -> None:
    from rich.syntax import Syntax

    runtime.output.render(Syntax(toml_text, "toml", background_color="default", word_wrap=True))


def _emit_config_change(runtime: Runtime, change: ConfigChange) -> None:
    payload = change.to_dict()
    if runtime.json_output:
        runtime.output.emit_json(payload)
        return
    if change.operation == "set":
        display = _format_config_value(payload["value"])
        if not change.changed:
            runtime.output.line(f"{change.key} is already {display}.")
        elif runtime.dry_run:
            runtime.output.line(f"[dry-run] Would set {change.key} = {display} in {change.path}")
        else:
            runtime.output.success(f"Set {change.key} = {display} in {change.path}")
        return
    if not change.changed:
        runtime.output.line(f"{change.key} is already unset.")
    elif runtime.dry_run:
        runtime.output.line(f"[dry-run] Would unset {change.key} in {change.path}")
    else:
        runtime.output.success(f"Unset {change.key} in {change.path}")


def _create_app() -> typer.Typer:
    app = new_group("config", "Configure, inspect, validate, initialize, and edit Heybe settings.")

    @app.command("init")
    def config_init(
        ctx: typer.Context,
        force: Annotated[
            bool,
            typer.Option("--force", help="Overwrite existing files."),
        ] = False,
        jobs: Annotated[
            bool,
            typer.Option("--jobs", help="Also initialize jobs.toml."),
        ] = False,
        scripts: Annotated[
            bool,
            typer.Option("--scripts", help="Also initialize scripts.toml."),
        ] = False,
        all_files: Annotated[
            bool,
            typer.Option("--all", help="Initialize config.toml, jobs.toml, and scripts.toml."),
        ] = False,
    ) -> None:
        """Create default configuration files."""

        runtime = runtime_from_context(ctx)

        def action() -> list[Path]:
            return init_config_files(
                runtime.paths,
                force=force,
                include_jobs=jobs or all_files,
                include_scripts=scripts or all_files,
                dry_run=runtime.dry_run,
            )

        created = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(
                {"created": [str(path) for path in created], "dry_run": runtime.dry_run}
            )
        else:
            if runtime.dry_run:
                for path in created:
                    runtime.output.line(f"[dry-run] Would create {path}")
                config_text = DEFAULT_CONFIG_TOML
            else:
                for path in created:
                    runtime.output.line(str(path))
                runtime.output.success("Configuration initialized.")
                config_text = runtime.paths.config_file.read_text(encoding="utf-8")
            runtime.output.line("")
            runtime.output.line("Available configuration:")
            _render_configuration(runtime, config_text)

    @app.command("show")
    def config_show(ctx: typer.Context) -> None:
        """Show the effective configuration (TOML or JSON)."""

        runtime = runtime_from_context(ctx)

        def action() -> tuple[object, dict[str, object], str]:
            return show_config(runtime.paths.config_file, runtime.env)

        _config, data, toml_text = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(data)
        else:
            runtime.output.raw_stdout(toml_text)

    @app.command("set")
    def config_set(
        ctx: typer.Context,
        key: Annotated[
            str,
            typer.Argument(
                help="Dotted key, for example music.library, music.cookie_file, or tools.ffmpeg."
            ),
        ],
        value: Annotated[
            str,
            typer.Argument(help="New value. Use 'heybe config unset KEY' to reset a setting."),
        ],
    ) -> None:
        """Set a configuration value in config.toml."""

        runtime = runtime_from_context(ctx)
        change = execute_action(
            runtime,
            lambda: set_config_value(
                runtime.paths.config_file, key, value, dry_run=runtime.dry_run
            ),
        )
        _emit_config_change(runtime, change)

    @app.command("unset")
    def config_unset(
        ctx: typer.Context,
        key: Annotated[
            str,
            typer.Argument(
                help="Dotted key to reset, for example music.cookie_file or tools.spotdl."
            ),
        ],
    ) -> None:
        """Remove a configuration setting so its default applies."""

        runtime = runtime_from_context(ctx)
        change = execute_action(
            runtime,
            lambda: unset_config_value(runtime.paths.config_file, key, dry_run=runtime.dry_run),
        )
        _emit_config_change(runtime, change)

    @app.command("validate")
    def config_validate(ctx: typer.Context) -> None:
        """Validate the configuration file."""

        runtime = runtime_from_context(ctx)
        execute_action(
            runtime,
            lambda: validate_config(runtime.paths.config_file, runtime.env),
        )
        if runtime.json_output:
            runtime.output.emit_json({"valid": True, "path": str(runtime.paths.config_file)})
        else:
            runtime.output.success(f"Configuration is valid: {runtime.paths.config_file}")

    @app.command("path")
    def config_path(
        ctx: typer.Context,
        all_paths: Annotated[
            bool,
            typer.Option("--all", help="Show all Heybe XDG paths."),
        ] = False,
    ) -> None:
        """Show configuration paths."""

        runtime = runtime_from_context(ctx)
        if all_paths:
            mapping = runtime.paths.as_dict()
            if runtime.json_output:
                runtime.output.emit_json(mapping)
            else:
                for key, value in mapping.items():
                    runtime.output.line(f"{key} = {value}")
        else:
            if runtime.json_output:
                runtime.output.emit_json({"path": str(runtime.paths.config_file)})
            else:
                runtime.output.line(str(runtime.paths.config_file))

    @app.command("edit")
    def config_edit(ctx: typer.Context) -> None:
        """Open the configuration file in $VISUAL or $EDITOR."""

        runtime = runtime_from_context(ctx)

        def action() -> object:
            return edit_config(
                runtime.paths,
                runtime.env,
                runtime.processes,
                dry_run=runtime.dry_run,
                no_input=runtime.no_input,
                json_output=runtime.json_output,
            )

        result = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(
                {
                    "dry_run": bool(getattr(result, "dry_run", False)),
                    "command": list(getattr(result, "redacted_command", ())),
                    "path": str(runtime.paths.config_file),
                }
            )
        elif getattr(result, "dry_run", False):
            runtime.output.line(f"Would edit {runtime.paths.config_file}")
        else:
            runtime.output.success(f"Edited {runtime.paths.config_file}")

    return app


def create_app() -> typer.Typer:
    return _create_app()
