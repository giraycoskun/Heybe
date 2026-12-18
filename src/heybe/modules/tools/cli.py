"""CLI definitions for external tool discovery and inspection."""

from typing import Annotated, Any

import typer

from heybe.core.typer_utils import execute_action, new_group, runtime_from_context
from heybe.modules.tools.service import (
    doctor_tools,
    list_tools,
    spotdl_help,
    tool_version,
)


def _render_tool_list(entries: list[dict[str, Any]]) -> Any:
    from rich.table import Table

    table = Table(title="Supported tools")
    table.add_column("Tool", style="cyan")
    table.add_column("Status")
    table.add_column("Path")
    table.add_column("Description")
    for entry in entries:
        status = "[green]available[/green]" if entry["available"] else "[yellow]missing[/yellow]"
        table.add_row(
            entry["name"],
            status,
            entry["executable"] or "-",
            entry["description"],
        )
    return table


def _render_doctor(inspections: list[Any]) -> Any:
    from rich.table import Table

    table = Table(title="Tool doctor")
    table.add_column("Tool", style="cyan")
    table.add_column("Status")
    table.add_column("Version")
    table.add_column("Details")
    for inspection in inspections:
        status = (
            "[green]ok[/green]"
            if inspection.available and not inspection.error
            else "[yellow]missing[/yellow]"
            if not inspection.available
            else "[yellow]warning[/yellow]"
        )
        details = inspection.error or inspection.executable or inspection.install_hint
        table.add_row(
            inspection.name,
            status,
            inspection.version or "-",
            details,
        )
    return table


def _create_app() -> typer.Typer:
    app = new_group("tools", "Discover optional external tools and inspect their versions.")

    @app.command("list")
    def tools_list(ctx: typer.Context) -> None:
        """List supported external tools and whether they are installed."""

        runtime = runtime_from_context(ctx)
        entries = execute_action(runtime, lambda: list_tools(runtime.config, runtime.processes))
        if runtime.json_output:
            runtime.output.emit_json({"tools": entries})
        else:
            runtime.output.render(_render_tool_list(entries))

    @app.command("doctor")
    def tools_doctor(ctx: typer.Context) -> None:
        """Inspect all supported tools and report versions or missing dependencies."""

        runtime = runtime_from_context(ctx)
        inspections = execute_action(
            runtime, lambda: doctor_tools(runtime.config, runtime.processes)
        )
        if runtime.json_output:
            runtime.output.emit_json(
                {
                    "tools": [inspection.to_dict() for inspection in inspections],
                    "all_available": all(inspection.available for inspection in inspections),
                }
            )
        else:
            runtime.output.render(_render_doctor(inspections))

    @app.command("ffmpeg")
    def tools_ffmpeg(
        ctx: typer.Context,
        subcommand: Annotated[str, typer.Argument(help="Inspection action: version.")],
    ) -> None:
        """Inspect the FFmpeg binary."""

        runtime = runtime_from_context(ctx)
        if subcommand != "version":
            runtime.output.error(
                f"Unknown subcommand '{subcommand}' for 'tools ffmpeg'.",
                hint="Use 'heybe tools ffmpeg version'.",
            )
            raise typer.Exit(2)
        version, executable = execute_action(
            runtime, lambda: tool_version("ffmpeg", runtime.config, runtime.processes)
        )
        if runtime.json_output:
            runtime.output.emit_json(
                {"tool": "ffmpeg", "version": version, "executable": executable}
            )
        else:
            runtime.output.line(version)

    @app.command("ffprobe")
    def tools_ffprobe(
        ctx: typer.Context,
        subcommand: Annotated[str, typer.Argument(help="Inspection action: version.")],
    ) -> None:
        """Inspect the FFprobe binary."""

        runtime = runtime_from_context(ctx)
        if subcommand != "version":
            runtime.output.error(
                f"Unknown subcommand '{subcommand}' for 'tools ffprobe'.",
                hint="Use 'heybe tools ffprobe version'.",
            )
            raise typer.Exit(2)
        version, executable = execute_action(
            runtime, lambda: tool_version("ffprobe", runtime.config, runtime.processes)
        )
        if runtime.json_output:
            runtime.output.emit_json(
                {"tool": "ffprobe", "version": version, "executable": executable}
            )
        else:
            runtime.output.line(version)

    @app.command("spotdl")
    def tools_spotdl(
        ctx: typer.Context,
        subcommand: Annotated[str, typer.Argument(help="Inspection action: version or help.")],
    ) -> None:
        """Inspect the locally installed spotDL binary."""

        runtime = runtime_from_context(ctx)
        if subcommand == "version":
            version, executable = execute_action(
                runtime, lambda: tool_version("spotdl", runtime.config, runtime.processes)
            )
            if runtime.json_output:
                runtime.output.emit_json(
                    {"tool": "spotdl", "version": version, "executable": executable}
                )
            else:
                runtime.output.line(version)
            return
        if subcommand == "help":
            help_text, executable = execute_action(
                runtime, lambda: spotdl_help(runtime.config, runtime.processes)
            )
            if runtime.json_output:
                runtime.output.emit_json(
                    {"tool": "spotdl", "help": help_text, "executable": executable}
                )
            else:
                runtime.output.raw_stdout(help_text)
            return
        runtime.output.error(
            f"Unknown subcommand '{subcommand}' for 'tools spotdl'.",
            hint="Use 'heybe tools spotdl version' or 'heybe tools spotdl help'.",
        )
        raise typer.Exit(2)

    return app


def create_app() -> typer.Typer:
    return _create_app()
