"""CLI definitions for read-only filesystem utilities."""

from pathlib import Path
from typing import Annotated

import typer

from heybe.core.typer_utils import (
    execute_action,
    new_group,
    runtime_from_context,
    task_notification,
)
from heybe.modules.files.service import (
    DuplicateResult,
    LargestResult,
    checksum_file,
    duplicates_to_dict,
    find_duplicates,
    find_largest,
    largest_to_dict,
)
from heybe.ui.format import format_bytes


def _render_largest(result: LargestResult) -> object:
    from rich.table import Table

    table = Table(title=f"Largest files under {result.root}")
    table.add_column("#", justify="right", style="dim")
    table.add_column("Size", justify="right", style="green")
    table.add_column("Path", style="cyan")
    if not result.files:
        table.add_row("-", "-", "No files found.")
    for index, item in enumerate(result.files, start=1):
        table.add_row(str(index), format_bytes(item.size_bytes), str(item.path))
    return table


def _render_duplicates(result: DuplicateResult) -> object:
    from rich.table import Table
    from rich.text import Text

    if not result.groups:
        return Text("No duplicate files found.", style="green")
    table = Table(title=f"Duplicate files under {result.root}")
    table.add_column("Size", justify="right", style="green")
    table.add_column("SHA-256", style="dim")
    table.add_column("Files", style="cyan")
    for group in result.groups:
        table.add_row(
            format_bytes(group.size_bytes),
            group.sha256[:16] + "…",
            "\n".join(str(path) for path in group.files),
        )
    return table


def _create_app() -> typer.Typer:
    app = new_group(
        "files", "Read-only filesystem utilities: largest files, duplicates, checksums."
    )

    @app.command("largest")
    def files_largest(
        ctx: typer.Context,
        path: Annotated[str, typer.Argument(help="Directory or file to scan.")],
        limit: Annotated[
            int,
            typer.Option("--limit", "-n", help="Number of files to show.", min=1),
        ] = 20,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """List the largest files beneath PATH."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="files largest"):

            def action():
                with runtime.output.progress(f"Scanning {path}", total=None, transient=True):
                    return find_largest(path, limit=limit)

            result = execute_action(runtime, action)
            if runtime.json_output:
                runtime.output.emit_json(largest_to_dict(result))
            else:
                runtime.output.render(_render_largest(result))
                if runtime.verbose:
                    runtime.output.debug(
                        f"Scanned {result.total_scanned} files ({format_bytes(result.total_bytes)}), "
                        f"skipped {result.skipped}."
                    )

    @app.command("duplicates")
    def files_duplicates(
        ctx: typer.Context,
        path: Annotated[str, typer.Argument(help="Directory or file to scan.")],
        concurrency: Annotated[
            int | None,
            typer.Option(
                "--concurrency",
                "-j",
                min=1,
                max=32,
                help="Maximum duplicate candidates hashed concurrently. Defaults to files.concurrency.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Find duplicate files beneath PATH."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="files duplicates"):

            def action() -> DuplicateResult:
                resolved = (
                    concurrency if concurrency is not None else runtime.config.files.concurrency
                )
                with runtime.output.progress(
                    f"Finding duplicates in {path}", total=None, transient=True
                ) as progress:
                    return find_duplicates(
                        path,
                        concurrency=resolved,
                        on_total=progress.set_total,
                        on_complete=lambda _candidate: progress.advance(),
                    )

            result = execute_action(runtime, action)
            if runtime.json_output:
                runtime.output.emit_json(duplicates_to_dict(result))
            else:
                runtime.output.render(_render_duplicates(result))
                if runtime.verbose:
                    runtime.output.debug(
                        f"Scanned {result.total_scanned} files; "
                        f"{result.duplicate_files} redundant files; "
                        f"{format_bytes(result.reclaimable_bytes)} reclaimable."
                    )

    @app.command("checksum")
    def files_checksum(
        ctx: typer.Context,
        file: Annotated[Path, typer.Argument(help="File to hash.")],
        algorithm: Annotated[
            str,
            typer.Option("--algorithm", "-a", help="Hash algorithm (e.g. sha256, sha1, md5)."),
        ] = "sha256",
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Compute a streaming checksum for FILE."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="files checksum"):

            def action():
                with runtime.output.progress(
                    f"Hashing {file}", total=None, transient=True, unit="bytes"
                ) as progress:
                    return checksum_file(
                        file,
                        algorithm=algorithm,
                        on_total=progress.set_total,
                        on_bytes_read=progress.advance,
                    )

            result = execute_action(runtime, action)
            if runtime.json_output:
                runtime.output.emit_json(
                    {
                        "path": str(result.path),
                        "algorithm": result.algorithm,
                        "digest": result.digest,
                        "size_bytes": result.size_bytes,
                    }
                )
            else:
                runtime.output.line(f"{result.digest}  {result.path}")

    return app


def create_app() -> typer.Typer:
    return _create_app()
