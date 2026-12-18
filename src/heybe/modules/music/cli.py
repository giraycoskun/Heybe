"""CLI definitions for spotDL playlist folders and music library synchronization."""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import typer

from heybe.core.redaction import format_command
from heybe.core.typer_utils import (
    execute_action,
    new_group,
    runtime_from_context,
    task_notification,
)
from heybe.integrations.spotdl import SpotDLAdapter
from heybe.modules.music.service import (
    SyncReport,
    create_playlist,
    sync_library,
    sync_playlist,
)


def _spotdl_adapter(runtime: Any) -> SpotDLAdapter:
    return SpotDLAdapter(
        runner=runtime.processes,
        path_override=runtime.config.tools.spotdl,
    )


def _library_value(runtime: Any, override: Path | None) -> str | Path:
    return override if override is not None else runtime.config.music.library


def _cookie_value(runtime: Any, override: Path | None) -> str | Path | None:
    return override if override is not None else runtime.config.music.cookie_file


def _output_callback(runtime: Any) -> Callable[[str, str], None] | None:
    if runtime.json_output or runtime.dry_run or runtime.quiet:
        return None

    def _on_output(stream_name: str, line: str) -> None:
        if stream_name == "stderr":
            runtime.output.raw_stderr(line)
        else:
            runtime.output.raw_stdout(line)

    return _on_output


def _emit_report(runtime: Any, report: SyncReport) -> None:
    if runtime.json_output:
        runtime.output.emit_json(report.to_dict())
        failures = [result for result in report.results if not result.ok]
        if failures:
            runtime.output.error(f"{len(failures)} of {len(report.results)} music sync(s) failed.")
        if report.exit_code != 0:
            raise typer.Exit(report.exit_code)
        return

    if not report.results:
        runtime.output.line(f"No .spotdl sync files found in {report.library}.")
        return

    for result in report.results:
        if result.ok and result.dry_run:
            if report.operation == "create":
                runtime.output.line(
                    f"[dry-run] Would create playlist folder '{result.playlist}' and sync "
                    f"with spotDL: {result.sync_file}"
                )
            else:
                runtime.output.line(
                    f"[dry-run] Would sync playlist '{result.playlist}': {result.sync_file}"
                )
            runtime.output.debug(f"Command: {format_command(result.command)}")
        elif result.ok:
            if report.operation == "create":
                runtime.output.success(
                    f"Created and synced playlist '{result.playlist}': {result.sync_file}"
                )
            else:
                runtime.output.success(f"Synced playlist '{result.playlist}': {result.sync_file}")
        else:
            runtime.output.error(
                f"Playlist '{result.playlist}' failed: {result.error}",
                hint=result.hint,
            )
    if report.exit_code != 0:
        raise typer.Exit(report.exit_code)


def _create_app() -> typer.Typer:
    app = new_group("music", "Create spotDL playlist folders and synchronize your music library.")

    @app.command("create")
    def music_create(
        ctx: typer.Context,
        name: Annotated[
            str,
            typer.Argument(metavar="NAME", help="Playlist folder name inside the music library."),
        ],
        query: Annotated[
            str,
            typer.Argument(
                metavar="QUERY",
                help="Spotify playlist URL or another spotDL query for the playlist.",
            ),
        ],
        library: Annotated[
            Path | None,
            typer.Option(
                "--library",
                metavar="PATH",
                help="Music library folder. Defaults to music.library.",
            ),
        ] = None,
        cookie_file: Annotated[
            Path | None,
            typer.Option(
                "--cookie-file",
                metavar="PATH",
                help="YouTube Music cookies.txt file. Defaults to music.cookie_file.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Create a playlist folder and run its initial spotDL sync."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="music create"):

            def action() -> SyncReport:
                with runtime.output.progress(
                    f"Syncing playlist '{name}'", total=1, transient=True
                ) as progress:
                    return create_playlist(
                        name,
                        query,
                        library=_library_value(runtime, library),
                        cookie_file=_cookie_value(runtime, cookie_file),
                        spotdl=_spotdl_adapter(runtime),
                        runner=runtime.processes,
                        dry_run=runtime.dry_run,
                        on_output=_output_callback(runtime),
                        on_total=progress.set_total,
                        on_complete=lambda _result: progress.advance(),
                    )

            report = execute_action(runtime, action)
            _emit_report(runtime, report)

    @app.command("sync")
    def music_sync(
        ctx: typer.Context,
        name: Annotated[
            str,
            typer.Argument(metavar="NAME", help="Playlist folder name inside the music library."),
        ],
        library: Annotated[
            Path | None,
            typer.Option(
                "--library",
                metavar="PATH",
                help="Music library folder. Defaults to music.library.",
            ),
        ] = None,
        cookie_file: Annotated[
            Path | None,
            typer.Option(
                "--cookie-file",
                metavar="PATH",
                help="YouTube Music cookies.txt file. Defaults to music.cookie_file.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Synchronize one playlist folder's .spotdl sync file(s) with spotDL."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="music sync"):

            def action() -> SyncReport:
                with runtime.output.progress(
                    f"Syncing playlist '{name}'", total=None, transient=True
                ) as progress:
                    return sync_playlist(
                        name,
                        library=_library_value(runtime, library),
                        cookie_file=_cookie_value(runtime, cookie_file),
                        spotdl=_spotdl_adapter(runtime),
                        runner=runtime.processes,
                        dry_run=runtime.dry_run,
                        on_output=_output_callback(runtime),
                        on_total=progress.set_total,
                        on_complete=lambda _result: progress.advance(),
                    )

            report = execute_action(runtime, action)
            _emit_report(runtime, report)

    @app.command("sync-all")
    def music_sync_all(
        ctx: typer.Context,
        library: Annotated[
            Path | None,
            typer.Option(
                "--library",
                metavar="PATH",
                help="Music library folder. Defaults to music.library.",
            ),
        ] = None,
        cookie_file: Annotated[
            Path | None,
            typer.Option(
                "--cookie-file",
                metavar="PATH",
                help="YouTube Music cookies.txt file. Defaults to music.cookie_file.",
            ),
        ] = None,
        concurrency: Annotated[
            int | None,
            typer.Option(
                "--concurrency",
                "-j",
                min=1,
                max=32,
                help="Maximum playlist folders synced concurrently. Defaults to music.concurrency.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Discover every .spotdl sync file in the library and sync them all."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="music sync-all"):

            def action() -> SyncReport:
                resolved = (
                    concurrency if concurrency is not None else runtime.config.music.concurrency
                )
                with runtime.output.progress(
                    "Syncing music library", total=None, transient=True
                ) as progress:
                    return sync_library(
                        library=_library_value(runtime, library),
                        cookie_file=_cookie_value(runtime, cookie_file),
                        spotdl=_spotdl_adapter(runtime),
                        runner=runtime.processes,
                        dry_run=runtime.dry_run,
                        concurrency=resolved,
                        on_output=_output_callback(runtime),
                        on_total=progress.set_total,
                        on_complete=lambda _result: progress.advance(),
                    )

            report = execute_action(runtime, action)
            _emit_report(runtime, report)

    return app


def create_app() -> typer.Typer:
    return _create_app()
