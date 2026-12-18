"""CLI definitions for system inspection utilities."""

from typing import Annotated, Any

import typer

from heybe.core.typer_utils import execute_action, new_group, runtime_from_context
from heybe.modules.system.service import disk_usage_entries, memory_info, system_report
from heybe.ui.format import format_bytes, format_duration


def _render_disk_table(entries: list[dict[str, Any]]) -> Any:
    from rich.table import Table

    table = Table(title="Disk usage", show_lines=False)
    table.add_column("Mount", style="cyan", no_wrap=False)
    table.add_column("Device")
    table.add_column("Filesystem")
    table.add_column("Size", justify="right")
    table.add_column("Used", justify="right")
    table.add_column("Free", justify="right")
    table.add_column("Use%", justify="right")
    for entry in entries:
        table.add_row(
            entry["mountpoint"],
            entry["device"] or "-",
            entry["fstype"] or "-",
            format_bytes(entry["total_bytes"]),
            format_bytes(entry["used_bytes"]),
            format_bytes(entry["free_bytes"]),
            f"{entry['percent']:.1f}%",
        )
    return table


def _render_memory_table(data: dict[str, Any]) -> Any:
    from rich.table import Table

    table = Table(title="Memory", show_header=True)
    table.add_column("Type", style="cyan")
    table.add_column("Total", justify="right")
    table.add_column("Used", justify="right")
    table.add_column("Available/Free", justify="right")
    table.add_column("Use%", justify="right")
    memory = data["memory"]
    swap = data["swap"]
    table.add_row(
        "RAM",
        format_bytes(memory["total_bytes"]),
        format_bytes(memory["used_bytes"]),
        format_bytes(memory["available_bytes"]),
        f"{memory['percent']:.1f}%",
    )
    table.add_row(
        "Swap",
        format_bytes(swap["total_bytes"]),
        format_bytes(swap["used_bytes"]),
        format_bytes(swap["free_bytes"]),
        f"{swap['percent']:.1f}%",
    )
    return table


def _render_report(data: dict[str, Any]) -> Any:
    from rich.console import Group
    from rich.table import Table

    platform_info = data["platform"]
    system_table = Table.grid(padding=(0, 2))
    system_table.add_column(style="bold cyan", no_wrap=True)
    system_table.add_column()
    system_table.add_row("Hostname", str(data["hostname"]))
    system_table.add_row(
        "Platform",
        f"{platform_info.get('system', '')} {platform_info.get('release', '')} "
        f"({platform_info.get('machine', '')})",
    )
    system_table.add_row("Python", str(data["python"]["version"]))
    system_table.add_row("Heybe", str(data["heybe"]["version"]))
    cpu = data["cpu"]
    system_table.add_row(
        "CPU cores",
        f"{cpu.get('logical_cores')} logical / {cpu.get('physical_cores')} physical",
    )
    if cpu.get("load_average") is not None:
        system_table.add_row(
            "Load average", ", ".join(f"{value:.2f}" for value in cpu["load_average"])
        )
    if data.get("uptime_seconds") is not None:
        system_table.add_row("Uptime", format_duration(data["uptime_seconds"]))

    parts: list[Any] = [system_table]
    memory = data.get("memory") or {}
    if memory:
        memory_table = Table(title="Memory")
        memory_table.add_column("Total", justify="right")
        memory_table.add_column("Used", justify="right")
        memory_table.add_column("Available", justify="right")
        memory_table.add_column("Use%", justify="right")
        memory_table.add_row(
            format_bytes(memory["total_bytes"]),
            format_bytes(memory["used_bytes"]),
            format_bytes(memory["available_bytes"]),
            f"{memory['percent']:.1f}%",
        )
        parts.append(memory_table)
    disk = data.get("disk") or {}
    if disk:
        disk_table = Table(title=f"Disk ({disk['mountpoint']})")
        disk_table.add_column("Total", justify="right")
        disk_table.add_column("Used", justify="right")
        disk_table.add_column("Free", justify="right")
        disk_table.add_column("Use%", justify="right")
        disk_table.add_row(
            format_bytes(disk["total_bytes"]),
            format_bytes(disk["used_bytes"]),
            format_bytes(disk["free_bytes"]),
            f"{disk['percent']:.1f}%",
        )
        parts.append(disk_table)
    return Group(*parts)


def _create_app() -> typer.Typer:
    app = new_group("system", "System utilities: disk, memory, and machine report.")

    @app.command("disk")
    def system_disk(
        ctx: typer.Context,
        path: Annotated[
            str | None,
            typer.Argument(help="Optional path to inspect instead of all mounted filesystems."),
        ] = None,
    ) -> None:
        """Show disk usage for mounted filesystems or a specific path."""

        runtime = runtime_from_context(ctx)
        entries = execute_action(runtime, lambda: disk_usage_entries(path))
        if runtime.json_output:
            runtime.output.emit_json({"partitions": entries})
        else:
            runtime.output.render(_render_disk_table(entries))

    @app.command("memory")
    def system_memory(ctx: typer.Context) -> None:
        """Show RAM and swap usage."""

        runtime = runtime_from_context(ctx)
        data = execute_action(runtime, memory_info)
        if runtime.json_output:
            runtime.output.emit_json(data)
        else:
            runtime.output.render(_render_memory_table(data))

    @app.command("report")
    def system_report_command(ctx: typer.Context) -> None:
        """Show a combined system report."""

        runtime = runtime_from_context(ctx)
        data = execute_action(runtime, system_report)
        if runtime.json_output:
            runtime.output.emit_json(data)
        else:
            runtime.output.render(_render_report(data))

    return app


def create_app() -> typer.Typer:
    return _create_app()
