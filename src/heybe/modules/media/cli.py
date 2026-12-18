"""CLI definitions for local media utilities."""

from pathlib import Path
from typing import Annotated, Any

import typer

from heybe.core.typer_utils import (
    execute_action,
    new_group,
    runtime_from_context,
    task_notification,
)
from heybe.integrations.ffmpeg import FFmpegAdapter, FFprobeAdapter
from heybe.modules.media.service import (
    MediaOutcome,
    compress_media,
    convert_media,
    display_outcome_command,
    extract_subtitles,
    list_subtitle_streams,
    outcome_payload,
    probe_media,
    thumbnail_media,
)
from heybe.ui.format import format_bytes, format_duration


def _render_media_info(data: dict[str, Any]) -> Any:
    from rich.console import Group
    from rich.table import Table

    summary = Table(title=f"Media info: {data['path']}")
    summary.add_column("Field", style="bold cyan", no_wrap=True)
    summary.add_column("Value")
    format_data = data["format"]
    summary.add_row("Format", str(format_data.get("name") or "-"))
    duration = format_data.get("duration_seconds")
    summary.add_row("Duration", format_duration(duration) if duration is not None else "-")
    size_bytes = format_data.get("size_bytes")
    summary.add_row("Size", format_bytes(size_bytes) if size_bytes is not None else "-")
    bit_rate = format_data.get("bit_rate")
    summary.add_row("Bit rate", f"{bit_rate / 1000:.0f} kb/s" if bit_rate else "-")
    summary.add_row("Streams", str(format_data.get("stream_count") or len(data["streams"])))

    streams = Table(title="Streams")
    streams.add_column("#", justify="right", style="dim")
    streams.add_column("Type", style="cyan")
    streams.add_column("Codec")
    streams.add_column("Details")
    streams.add_column("Language")
    streams.add_column("Title")
    for stream in data["streams"]:
        details = ""
        if stream["type"] == "video":
            width = stream.get("width")
            height = stream.get("height")
            fps = stream.get("fps")
            parts = []
            if width and height:
                parts.append(f"{width}x{height}")
            if fps:
                parts.append(f"{fps:g} fps")
            if stream.get("pixel_format"):
                parts.append(str(stream["pixel_format"]))
            details = ", ".join(parts)
        elif stream["type"] == "audio":
            sample_rate = stream.get("sample_rate")
            channels = stream.get("channels")
            parts = []
            if sample_rate:
                parts.append(f"{sample_rate} Hz")
            if channels:
                parts.append(f"{channels} ch")
            details = ", ".join(parts)
        streams.add_row(
            str(stream["index"]),
            str(stream["type"]),
            str(stream.get("codec") or "-"),
            details or "-",
            str(stream.get("language") or "-"),
            str(stream.get("title") or "-"),
        )
    return Group(summary, streams)


def _render_subtitle_list(data: dict[str, Any]) -> Any:
    from rich.table import Table
    from rich.text import Text

    streams = data["subtitle_streams"]
    if not streams:
        return Text("No subtitle streams found.", style="yellow")
    table = Table(title=f"Subtitle streams: {data['path']}")
    table.add_column("Stream", justify="right", style="cyan")
    table.add_column("Codec")
    table.add_column("Language")
    table.add_column("Title")
    table.add_column("Default")
    for stream in streams:
        table.add_row(
            str(stream["index"]),
            str(stream.get("codec") or "-"),
            str(stream.get("language") or "-"),
            str(stream.get("title") or "-"),
            "yes" if stream.get("default") else "no",
        )
    return table


def _emit_outcomes(
    runtime: Any,
    *,
    operation: str,
    concurrency: int,
    outcomes: list[MediaOutcome],
) -> None:
    if runtime.json_output:
        runtime.output.emit_json(
            outcome_payload(
                operation,
                outcomes,
                concurrency=concurrency,
                dry_run=runtime.dry_run,
            )
        )
    else:
        for outcome in outcomes:
            if outcome.ok:
                if outcome.dry_run:
                    runtime.output.line(
                        f"[dry-run] {operation} {outcome.input_path} -> {outcome.output_path}"
                    )
                    if outcome.command:
                        runtime.output.debug(f"Command: {display_outcome_command(outcome)}")
                else:
                    runtime.output.success(
                        f"{operation.capitalize()}: {outcome.input_path} -> {outcome.output_path}"
                    )
            else:
                runtime.output.error(
                    f"{operation} failed for {outcome.input_path}: {outcome.error}",
                    hint=outcome.hint,
                )
    failures = [outcome for outcome in outcomes if not outcome.ok]
    if failures:
        if runtime.json_output:
            runtime.output.error(f"{len(failures)} of {len(outcomes)} operation(s) failed.")
        code = next((outcome.exit_code for outcome in failures if outcome.exit_code), 1)
        raise typer.Exit(code)


def _create_app() -> typer.Typer:
    app = new_group("media", "Local media inspection and FFmpeg processing.")

    @app.command("info")
    def media_info(
        ctx: typer.Context,
        input_path: Annotated[Path, typer.Argument(metavar="INPUT", help="Media file to inspect.")],
    ) -> None:
        """Show media format and stream information using FFprobe."""

        runtime = runtime_from_context(ctx)

        def action() -> dict[str, Any]:
            adapter = FFprobeAdapter(
                runner=runtime.processes,
                path_override=runtime.config.tools.ffprobe,
            )
            return probe_media(input_path, adapter)

        data = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(data)
        else:
            runtime.output.render(_render_media_info(data))

    @app.command("convert")
    def media_convert(
        ctx: typer.Context,
        inputs: Annotated[list[Path], typer.Argument(metavar="INPUT", help="Input media file(s).")],
        output_format: Annotated[
            str,
            typer.Option("--format", "-f", help="Target container/format (e.g. mp4, mkv, mp3)."),
        ],
        output: Annotated[
            Path | None,
            typer.Option("--output", "-o", help="Output path, or existing directory for batches."),
        ] = None,
        overwrite: Annotated[
            bool,
            typer.Option("--overwrite", help="Overwrite existing output files."),
        ] = False,
        concurrency: Annotated[
            int | None,
            typer.Option(
                "--concurrency",
                "-j",
                min=1,
                max=32,
                help="Maximum concurrent operations. Defaults to media.concurrency.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Convert local media files with FFmpeg."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="media convert"):

            def action() -> tuple[int, list[MediaOutcome]]:
                resolved = (
                    concurrency if concurrency is not None else runtime.config.media.concurrency
                )
                adapter = FFmpegAdapter(
                    runner=runtime.processes,
                    path_override=runtime.config.tools.ffmpeg,
                )
                with runtime.output.progress("Converting media", total=len(inputs)) as progress:
                    outcomes = convert_media(
                        inputs,
                        output_format=output_format,
                        output=output,
                        overwrite=overwrite,
                        dry_run=runtime.dry_run,
                        concurrency=resolved,
                        ffmpeg=adapter,
                        runner=runtime.processes,
                        on_complete=lambda _outcome: progress.advance(),
                    )
                return resolved, outcomes

            resolved, outcomes = execute_action(runtime, action)
            _emit_outcomes(
                runtime,
                operation="convert",
                concurrency=resolved,
                outcomes=outcomes,
            )

    @app.command("compress")
    def media_compress(
        ctx: typer.Context,
        inputs: Annotated[list[Path], typer.Argument(metavar="INPUT", help="Input media file(s).")],
        preset: Annotated[
            str,
            typer.Option("--preset", "-p", help="Compression preset: small, balanced, or high."),
        ] = "balanced",
        output: Annotated[
            Path | None,
            typer.Option("--output", "-o", help="Output path, or existing directory for batches."),
        ] = None,
        overwrite: Annotated[
            bool,
            typer.Option("--overwrite", help="Overwrite existing output files."),
        ] = False,
        concurrency: Annotated[
            int | None,
            typer.Option(
                "--concurrency",
                "-j",
                min=1,
                max=32,
                help="Maximum concurrent operations. Defaults to media.concurrency.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Compress video files using a quality preset."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="media compress"):

            def action() -> tuple[int, list[MediaOutcome]]:
                resolved = (
                    concurrency if concurrency is not None else runtime.config.media.concurrency
                )
                adapter = FFmpegAdapter(
                    runner=runtime.processes,
                    path_override=runtime.config.tools.ffmpeg,
                )
                with runtime.output.progress("Compressing media", total=len(inputs)) as progress:
                    outcomes = compress_media(
                        inputs,
                        preset_name=preset,
                        output=output,
                        overwrite=overwrite,
                        dry_run=runtime.dry_run,
                        concurrency=resolved,
                        ffmpeg=adapter,
                        runner=runtime.processes,
                        on_complete=lambda _outcome: progress.advance(),
                    )
                return resolved, outcomes

            resolved, outcomes = execute_action(runtime, action)
            _emit_outcomes(
                runtime,
                operation="compress",
                concurrency=resolved,
                outcomes=outcomes,
            )

    @app.command("thumbnail")
    def media_thumbnail(
        ctx: typer.Context,
        inputs: Annotated[list[Path], typer.Argument(metavar="INPUT", help="Input media file(s).")],
        at: Annotated[
            str,
            typer.Option("--at", help="Timestamp to capture (seconds, MM:SS, or HH:MM:SS)."),
        ] = "00:00:01",
        output: Annotated[
            Path | None,
            typer.Option("--output", "-o", help="Output path, or existing directory for batches."),
        ] = None,
        overwrite: Annotated[
            bool,
            typer.Option("--overwrite", help="Overwrite existing output files."),
        ] = False,
        concurrency: Annotated[
            int | None,
            typer.Option(
                "--concurrency",
                "-j",
                min=1,
                max=32,
                help="Maximum concurrent operations. Defaults to media.concurrency.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Extract a single-frame JPEG thumbnail from video files."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="media thumbnail"):

            def action() -> tuple[int, list[MediaOutcome]]:
                resolved = (
                    concurrency if concurrency is not None else runtime.config.media.concurrency
                )
                adapter = FFmpegAdapter(
                    runner=runtime.processes,
                    path_override=runtime.config.tools.ffmpeg,
                )
                with runtime.output.progress("Creating thumbnails", total=len(inputs)) as progress:
                    outcomes = thumbnail_media(
                        inputs,
                        at=at,
                        output=output,
                        overwrite=overwrite,
                        dry_run=runtime.dry_run,
                        concurrency=resolved,
                        ffmpeg=adapter,
                        runner=runtime.processes,
                        on_complete=lambda _outcome: progress.advance(),
                    )
                return resolved, outcomes

            resolved, outcomes = execute_action(runtime, action)
            _emit_outcomes(
                runtime,
                operation="thumbnail",
                concurrency=resolved,
                outcomes=outcomes,
            )

    subtitles_app = new_group("subtitles", "List and extract subtitle streams from media files.")

    @subtitles_app.command("list")
    def media_subtitles_list(
        ctx: typer.Context,
        input_path: Annotated[Path, typer.Argument(metavar="INPUT", help="Media file to inspect.")],
    ) -> None:
        """List subtitle streams in a media file."""

        runtime = runtime_from_context(ctx)

        def action() -> dict[str, Any]:
            adapter = FFprobeAdapter(
                runner=runtime.processes,
                path_override=runtime.config.tools.ffprobe,
            )
            return list_subtitle_streams(input_path, adapter)

        data = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(data)
        else:
            runtime.output.render(_render_subtitle_list(data))

    @subtitles_app.command("extract")
    def media_subtitles_extract(
        ctx: typer.Context,
        inputs: Annotated[list[Path], typer.Argument(metavar="INPUT", help="Input media file(s).")],
        stream: Annotated[
            int,
            typer.Option("--stream", help="Absolute stream index from 'media subtitles list'."),
        ],
        output_format: Annotated[
            str,
            typer.Option("--format", "-f", help="Subtitle format: srt, vtt, or ass."),
        ] = "srt",
        output: Annotated[
            Path | None,
            typer.Option("--output", "-o", help="Output path, or existing directory for batches."),
        ] = None,
        overwrite: Annotated[
            bool,
            typer.Option("--overwrite", help="Overwrite existing output files."),
        ] = False,
        concurrency: Annotated[
            int | None,
            typer.Option(
                "--concurrency",
                "-j",
                min=1,
                max=32,
                help="Maximum concurrent operations. Defaults to media.concurrency.",
            ),
        ] = None,
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Extract a subtitle stream to SRT, VTT, or ASS."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="media subtitles extract"):

            def action() -> tuple[int, list[MediaOutcome]]:
                resolved = (
                    concurrency if concurrency is not None else runtime.config.media.concurrency
                )
                adapter = FFmpegAdapter(
                    runner=runtime.processes,
                    path_override=runtime.config.tools.ffmpeg,
                )
                with runtime.output.progress("Extracting subtitles", total=len(inputs)) as progress:
                    outcomes = extract_subtitles(
                        inputs,
                        stream_index=stream,
                        output_format=output_format,
                        output=output,
                        overwrite=overwrite,
                        dry_run=runtime.dry_run,
                        concurrency=resolved,
                        ffmpeg=adapter,
                        runner=runtime.processes,
                        on_complete=lambda _outcome: progress.advance(),
                    )
                return resolved, outcomes

            resolved, outcomes = execute_action(runtime, action)
            _emit_outcomes(
                runtime,
                operation="subtitles extract",
                concurrency=resolved,
                outcomes=outcomes,
            )

    app.add_typer(subtitles_app, name="subtitles")
    return app


def create_app() -> typer.Typer:
    return _create_app()
