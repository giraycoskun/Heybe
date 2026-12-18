"""CLI definitions for configuration management."""

from pathlib import Path
from typing import Annotated

import typer

from heybe.core.typer_utils import execute_action, new_group, runtime_from_context
from heybe.modules.config.service import (
    edit_config,
    init_config_files,
    show_config,
    validate_config,
)


def _create_app() -> typer.Typer:
    app = new_group("config", "Inspect, validate, initialize, and edit Heybe configuration.")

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
            else:
                for path in created:
                    runtime.output.line(str(path))
                runtime.output.success("Configuration initialized.")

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
