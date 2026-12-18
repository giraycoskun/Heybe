"""CLI definitions for custom script registration and execution."""

from pathlib import Path
from typing import Annotated, Any

import typer

from heybe.core.typer_utils import (
    execute_action,
    new_group,
    runtime_from_context,
    task_notification,
)
from heybe.modules.scripts.service import (
    add_script,
    list_scripts,
    process_exit_code,
    remove_script,
    run_script,
    script_to_dict,
    show_script,
)


def _render_script_list(scripts: list[dict[str, Any]]) -> Any:
    from rich.table import Table
    from rich.text import Text

    if not scripts:
        return Text("No scripts registered.", style="yellow")
    table = Table(title="Registered scripts")
    table.add_column("Name", style="cyan")
    table.add_column("Description")
    table.add_column("Path")
    table.add_column("Interpreter")
    for script in scripts:
        table.add_row(
            str(script["name"]),
            str(script.get("description") or "-"),
            str(script["path"]),
            str(script.get("interpreter") or "(direct executable)"),
        )
    return table


def _render_script_detail(script: dict[str, Any]) -> Any:
    from rich.table import Table

    table = Table(title=f"Script: {script['name']}")
    table.add_column("Field", style="bold cyan", no_wrap=True)
    table.add_column("Value")
    table.add_row("Description", str(script.get("description") or "-"))
    table.add_row("Path", str(script["path"]))
    table.add_row("Interpreter", str(script.get("interpreter") or "(direct executable)"))
    table.add_row("Working directory", str(script.get("working_directory") or "-"))
    env = script.get("env") or {}
    env_text = "\n".join(f"{key}={value}" for key, value in sorted(env.items())) or "-"
    table.add_row("Environment", env_text)
    table.add_row(
        "Timeout",
        f"{script['timeout']}s" if script.get("timeout") is not None else "default",
    )
    return table


def _create_app() -> typer.Typer:
    app = new_group("scripts", "Register and run your own local scripts.")

    @app.command("add")
    def scripts_add(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Registration name for the script.")],
        path: Annotated[Path, typer.Argument(help="Path to an existing script file.")],
        description: Annotated[
            str,
            typer.Option(
                "--description", "-d", help="Short description of the script. Defaults to empty."
            ),
        ] = "",
        interpreter: Annotated[
            str | None,
            typer.Option(
                "--interpreter", "-i", help="Interpreter executable (e.g. python3, bash)."
            ),
        ] = None,
        working_dir: Annotated[
            Path | None,
            typer.Option("--working-dir", help="Working directory for script execution."),
        ] = None,
        env: Annotated[
            list[str] | None,
            typer.Option(
                "--env", help="Environment mapping KEY=VALUE; values may reference ${VAR}."
            ),
        ] = None,
        timeout: Annotated[
            int | None,
            typer.Option(
                "--timeout",
                min=1,
                max=86400,
                help="Timeout in seconds. Defaults to scripts.default_timeout.",
            ),
        ] = None,
        force: Annotated[
            bool,
            typer.Option("--force", help="Replace an existing registration with the same name."),
        ] = False,
    ) -> None:
        """Register an existing script without modifying the original file."""

        runtime = runtime_from_context(ctx)

        def action() -> dict[str, Any]:
            definition = add_script(
                runtime.paths.scripts_file,
                name=name,
                path=path,
                description=description,
                interpreter=interpreter,
                working_directory=working_dir,
                env_items=env,
                timeout=timeout,
                force=force,
                dry_run=runtime.dry_run,
            )
            return script_to_dict(name, definition, redact=True)

        payload = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json({"script": payload, "dry_run": runtime.dry_run})
        elif runtime.dry_run:
            runtime.output.line(f"[dry-run] Would register script '{name}': {payload['path']}")
        else:
            runtime.output.success(f"Registered script '{name}': {payload['path']}")

    @app.command("list")
    def scripts_list(ctx: typer.Context) -> None:
        """List registered scripts."""

        runtime = runtime_from_context(ctx)
        scripts = execute_action(runtime, lambda: list_scripts(runtime.paths.scripts_file))
        if runtime.json_output:
            runtime.output.emit_json({"scripts": scripts})
        else:
            runtime.output.render(_render_script_list(scripts))

    @app.command("show")
    def scripts_show(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Registered script name.")],
    ) -> None:
        """Show a registered script's configuration."""

        runtime = runtime_from_context(ctx)
        script = execute_action(runtime, lambda: show_script(runtime.paths.scripts_file, name))
        if runtime.json_output:
            runtime.output.emit_json({"script": script})
        else:
            runtime.output.render(_render_script_detail(script))

    @app.command("remove")
    def scripts_remove(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Registered script name.")],
    ) -> None:
        """Remove a script registration without deleting the original file."""

        runtime = runtime_from_context(ctx)

        def action() -> tuple[Any, Path]:
            return remove_script(runtime.paths.scripts_file, name, dry_run=runtime.dry_run)

        _definition, original_path = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(
                {
                    "removed": name,
                    "script_path": str(original_path),
                    "dry_run": runtime.dry_run,
                }
            )
        elif runtime.dry_run:
            runtime.output.line(
                f"[dry-run] Would remove script registration '{name}'. "
                f"Original file untouched: {original_path}"
            )
        else:
            runtime.output.success(
                f"Removed script registration '{name}'. Original file untouched: {original_path}"
            )

    @app.command(
        "run",
        context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    )
    def scripts_run(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Registered script name.")],
        extra_args: Annotated[
            list[str] | None,
            typer.Argument(help="Additional arguments forwarded to the script."),
        ] = None,
        timeout: Annotated[
            int | None,
            typer.Option(
                "--timeout",
                min=1,
                max=86400,
                help="Timeout in seconds. Overrides the script timeout.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Run a registered script with optional additional arguments."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="scripts run"):
            forwarded = list(extra_args or []) + list(getattr(ctx, "args", []) or [])

            def action() -> Any:
                stream = not runtime.json_output and not runtime.dry_run

                def _on_output(stream_name: str, line: str) -> None:
                    if stream_name == "stderr":
                        runtime.output.raw_stderr(line)
                    else:
                        runtime.output.raw_stdout(line)

                with runtime.output.progress(
                    f"Running script '{name}'", total=None, transient=True
                ):
                    return run_script(
                        runtime.paths.scripts_file,
                        name,
                        forwarded,
                        runner=runtime.processes,
                        env=runtime.env,
                        default_timeout=runtime.config.scripts.default_timeout,
                        timeout_override=timeout,
                        dry_run=runtime.dry_run,
                        on_output=_on_output if stream else None,
                    )

            execution = execute_action(runtime, action)
            exit_code = process_exit_code(execution.process)
            if runtime.json_output:
                payload = execution.to_dict()
                payload["exit_code"] = exit_code
                runtime.output.emit_json(payload)
            elif execution.process.dry_run:
                from heybe.core.redaction import format_command

                runtime.output.line(
                    f"[dry-run] Would run script '{name}': {format_command(execution.command)}"
                )
                if execution.cwd:
                    runtime.output.debug(f"Working directory: {execution.cwd}")
                if execution.env_keys:
                    runtime.output.debug("Environment keys: " + ", ".join(execution.env_keys))
                if execution.timeout:
                    runtime.output.debug(f"Timeout: {execution.timeout}s")

            if exit_code != 0:
                if execution.process.timed_out:
                    runtime.output.error(f"Script '{name}' timed out after {execution.timeout}s.")
                elif execution.process.cancelled:
                    runtime.output.error(f"Script '{name}' was cancelled.")
                else:
                    runtime.output.error(f"Script '{name}' exited with code {exit_code}.")
                raise typer.Exit(exit_code)

    return app


def create_app() -> typer.Typer:
    return _create_app()
