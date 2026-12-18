"""Business logic for local media inspection and FFmpeg processing."""

from __future__ import annotations

import os
import re
import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from heybe.core.errors import HeybeError, NotFoundError, UsageError
from heybe.core.process import ProcessRunner, run_bounded_batch
from heybe.core.redaction import format_command, redact_args, redact_text
from heybe.integrations.ffmpeg import FFmpegAdapter, FFprobeAdapter

CONVERT_FORMATS = frozenset(
    {
        "mp4",
        "mkv",
        "webm",
        "mov",
        "avi",
        "mp3",
        "wav",
        "flac",
        "ogg",
        "m4a",
        "aac",
        "gif",
    }
)
SUBTITLE_CODECS = {"srt": "srt", "vtt": "webvtt", "ass": "ass"}


@dataclass(frozen=True)
class CompressPreset:
    name: str
    crf: int
    speed: str
    audio_bitrate: str
    max_height: int | None
    description: str


COMPRESS_PRESETS: dict[str, CompressPreset] = {
    "small": CompressPreset(
        name="small",
        crf=30,
        speed="slow",
        audio_bitrate="96k",
        max_height=720,
        description="Smaller output (720p max, CRF 30).",
    ),
    "balanced": CompressPreset(
        name="balanced",
        crf=26,
        speed="medium",
        audio_bitrate="128k",
        max_height=1080,
        description="Balanced size and quality (1080p max, CRF 26).",
    ),
    "high": CompressPreset(
        name="high",
        crf=22,
        speed="medium",
        audio_bitrate="192k",
        max_height=None,
        description="Higher quality (original resolution, CRF 22).",
    ),
}


@dataclass(frozen=True)
class MediaOutcome:
    operation: str
    input_path: str
    output_path: str
    ok: bool
    dry_run: bool
    command: tuple[str, ...]
    returncode: int | None = None
    duration_seconds: float = 0.0
    error: str | None = None
    hint: str | None = None
    exit_code: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "input": self.input_path,
            "output": self.output_path,
            "ok": self.ok,
            "dry_run": self.dry_run,
            "returncode": self.returncode,
            "duration_seconds": round(self.duration_seconds, 3),
            "error": self.error,
            "hint": self.hint,
            "command": list(redact_args(self.command)) if self.command else None,
        }


def validate_input_file(path: Path | str) -> Path:
    file_path = Path(path).expanduser()
    if not file_path.exists():
        raise NotFoundError(f"Input file does not exist: {file_path}")
    if not file_path.is_file():
        raise UsageError(f"Input path is not a file: {file_path}")
    return file_path


def validate_format(value: str) -> str:
    cleaned = value.strip().lower().lstrip(".")
    if cleaned not in CONVERT_FORMATS:
        allowed = ", ".join(sorted(CONVERT_FORMATS))
        raise UsageError(f"Unsupported output format '{value}'.", hint=f"Choose one of: {allowed}.")
    return cleaned


def validate_preset(value: str) -> CompressPreset:
    cleaned = value.strip().lower()
    preset = COMPRESS_PRESETS.get(cleaned)
    if preset is None:
        allowed = ", ".join(COMPRESS_PRESETS)
        raise UsageError(
            f"Unknown compression preset '{value}'.", hint=f"Choose one of: {allowed}."
        )
    return preset


def validate_subtitle_format(value: str) -> str:
    cleaned = value.strip().lower()
    if cleaned not in SUBTITLE_CODECS:
        allowed = ", ".join(SUBTITLE_CODECS)
        raise UsageError(
            f"Unsupported subtitle format '{value}'.", hint=f"Choose one of: {allowed}."
        )
    return cleaned


def validate_timestamp(value: str) -> str:
    cleaned = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", cleaned):
        return cleaned
    if re.fullmatch(r"\d+:[0-5]\d(?:\.\d+)?", cleaned):
        return cleaned
    if re.fullmatch(r"\d+:[0-5]\d:[0-5]\d(?:\.\d+)?", cleaned):
        return cleaned
    raise UsageError(
        f"Invalid timestamp '{value}'.",
        hint="Use seconds (e.g. 5.5), MM:SS, or HH:MM:SS.",
    )


def validate_concurrency(value: int) -> int:
    if value < 1 or value > 32:
        raise UsageError("Concurrency must be between 1 and 32.")
    return value


def _parse_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_fps(stream: dict[str, Any]) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = stream.get(key)
        if not raw or raw in {"0/0", "0/0.0"}:
            continue
        if isinstance(raw, str) and "/" in raw:
            numerator, denominator = raw.split("/", 1)
            try:
                den = float(denominator)
                if den == 0:
                    continue
                return round(float(numerator) / den, 3)
            except ValueError:
                continue
    return None


def summarize_probe(path: Path, raw: dict[str, Any]) -> dict[str, Any]:
    raw_format = raw.get("format")
    format_data: dict[str, Any] = raw_format if isinstance(raw_format, dict) else {}
    raw_streams = raw.get("streams")
    streams_raw: list[Any] = raw_streams if isinstance(raw_streams, list) else []
    streams: list[dict[str, Any]] = []
    for position, stream in enumerate(streams_raw):
        if not isinstance(stream, dict):
            continue
        tags = stream.get("tags") if isinstance(stream.get("tags"), dict) else {}
        disposition = (
            stream.get("disposition") if isinstance(stream.get("disposition"), dict) else {}
        )
        codec_type = str(stream.get("codec_type") or "unknown")
        entry: dict[str, Any] = {
            "index": _parse_int(stream.get("index"))
            if _parse_int(stream.get("index")) is not None
            else position,
            "type": codec_type,
            "codec": stream.get("codec_name"),
            "duration_seconds": _parse_float(stream.get("duration")),
            "bit_rate": _parse_int(stream.get("bit_rate")),
            "language": tags.get("language"),
            "title": tags.get("title"),
        }
        if codec_type == "video":
            entry.update(
                {
                    "width": _parse_int(stream.get("width")),
                    "height": _parse_int(stream.get("height")),
                    "fps": _parse_fps(stream),
                    "pixel_format": stream.get("pix_fmt"),
                }
            )
        elif codec_type == "audio":
            entry.update(
                {
                    "sample_rate": _parse_int(stream.get("sample_rate")),
                    "channels": _parse_int(stream.get("channels")),
                    "channel_layout": stream.get("channel_layout"),
                }
            )
        elif codec_type == "subtitle":
            entry["default"] = bool(disposition.get("default", 0))
        streams.append(entry)
    return {
        "path": str(path),
        "format": {
            "name": format_data.get("format_name"),
            "long_name": format_data.get("format_long_name"),
            "duration_seconds": _parse_float(format_data.get("duration")),
            "size_bytes": _parse_int(format_data.get("size")),
            "bit_rate": _parse_int(format_data.get("bit_rate")),
            "stream_count": _parse_int(format_data.get("nb_streams")) or len(streams),
        },
        "streams": streams,
    }


def probe_media(input_path: Path | str, ffprobe: FFprobeAdapter) -> dict[str, Any]:
    path = validate_input_file(input_path)
    raw = ffprobe.probe(path)
    return summarize_probe(path, raw)


def list_subtitle_streams(input_path: Path | str, ffprobe: FFprobeAdapter) -> dict[str, Any]:
    path = validate_input_file(input_path)
    raw = ffprobe.probe(path)
    summary = summarize_probe(path, raw)
    subtitles = [
        {
            "index": stream["index"],
            "codec": stream["codec"],
            "language": stream.get("language"),
            "title": stream.get("title"),
            "default": bool(stream.get("default", False)),
        }
        for stream in summary["streams"]
        if stream["type"] == "subtitle"
    ]
    return {"path": str(path), "subtitle_streams": subtitles}


def _prepare_io(
    inputs: Sequence[Path],
    output: Path | None,
    default_namer: Callable[[Path], str],
    *,
    overwrite: bool,
) -> tuple[list[Path], list[Path]]:
    if not inputs:
        raise UsageError("At least one input file is required.")
    input_paths = [validate_input_file(path) for path in inputs]
    default_outputs = [path.with_name(default_namer(path)) for path in input_paths]
    if output is not None:
        output_path = Path(output).expanduser()
        if len(input_paths) == 1:
            if output_path.exists() and output_path.is_dir():
                output_paths = [output_path / default_outputs[0].name]
            else:
                output_paths = [output_path]
        else:
            if output_path.exists() and output_path.is_dir():
                output_paths = [
                    output_path / default_output.name for default_output in default_outputs
                ]
            else:
                raise UsageError(
                    "--output must be an existing directory when processing multiple inputs."
                )
    else:
        output_paths = default_outputs

    for input_path, output_path in zip(input_paths, output_paths, strict=True):
        if output_path.exists() and not overwrite:
            raise UsageError(
                f"Output file already exists: {output_path}",
                hint="Use --overwrite or choose another --output path.",
            )
        if output_path.resolve() == input_path.resolve():
            raise UsageError(f"Output path must differ from input path: {output_path}")
    resolved_outputs = [path.resolve() for path in output_paths]
    if len(set(resolved_outputs)) != len(resolved_outputs):
        raise UsageError("Multiple inputs resolve to the same output path.")
    return input_paths, output_paths


def _execute_batch(
    operation: str,
    input_paths: list[Path],
    output_paths: list[Path],
    *,
    command_builder: Callable[[Path, Path], list[str]],
    runner: ProcessRunner,
    overwrite: bool,
    dry_run: bool,
    concurrency: int,
    on_complete: Callable[[MediaOutcome], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[MediaOutcome]:
    validate_concurrency(concurrency)
    if dry_run:
        outcomes: list[MediaOutcome] = []
        for input_path, output_path in zip(input_paths, output_paths, strict=True):
            command = command_builder(input_path, output_path)
            outcome = MediaOutcome(
                operation=operation,
                input_path=str(input_path),
                output_path=str(output_path),
                ok=True,
                dry_run=True,
                command=tuple(command),
            )
            outcomes.append(outcome)
            if on_complete is not None:
                on_complete(outcome)
        return outcomes

    cancel = cancel_event or threading.Event()

    def _process_one(pair: tuple[Path, Path]) -> MediaOutcome:
        input_path, output_path = pair
        temporary = output_path.with_name(
            f".{output_path.stem}.{uuid.uuid4().hex[:8]}.partial{output_path.suffix}"
        )
        command = command_builder(input_path, temporary)
        display_command = tuple(
            str(output_path) if str(part) == str(temporary) else str(part) for part in command
        )
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            result = runner.run(
                command,
                check=False,
                cancel_event=cancel,
            )
        except HeybeError as exc:
            temporary.unlink(missing_ok=True)
            return MediaOutcome(
                operation=operation,
                input_path=str(input_path),
                output_path=str(output_path),
                ok=False,
                dry_run=False,
                command=display_command,
                error=redact_text(exc.message),
                hint=exc.hint,
                exit_code=int(exc.exit_code),
            )
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            return MediaOutcome(
                operation=operation,
                input_path=str(input_path),
                output_path=str(output_path),
                ok=False,
                dry_run=False,
                command=display_command,
                error=redact_text(str(exc)),
                exit_code=1,
            )

        if result.ok:
            try:
                if not overwrite and output_path.exists():
                    raise UsageError(
                        f"Output file already exists: {output_path}",
                        hint="Use --overwrite or choose another --output path.",
                    )
                os.replace(temporary, output_path)
            except (OSError, HeybeError) as exc:
                temporary.unlink(missing_ok=True)
                return MediaOutcome(
                    operation=operation,
                    input_path=str(input_path),
                    output_path=str(output_path),
                    ok=False,
                    dry_run=False,
                    command=display_command,
                    returncode=result.returncode,
                    duration_seconds=result.duration_seconds,
                    error=redact_text(exc.message if isinstance(exc, HeybeError) else str(exc)),
                    hint=exc.hint if isinstance(exc, HeybeError) else None,
                    exit_code=int(exc.exit_code) if isinstance(exc, HeybeError) else 1,
                )
            return MediaOutcome(
                operation=operation,
                input_path=str(input_path),
                output_path=str(output_path),
                ok=True,
                dry_run=False,
                command=display_command,
                returncode=result.returncode,
                duration_seconds=result.duration_seconds,
            )

        temporary.unlink(missing_ok=True)
        if result.cancelled:
            error = "Operation was cancelled."
            exit_code = 130
        elif result.timed_out:
            error = "Operation timed out."
            exit_code = 4
        else:
            stderr_tail = result.stderr.strip()
            detail = ""
            if stderr_tail:
                last_line = stderr_tail.splitlines()[-1][:400]
                detail = f" {redact_text(last_line)}"
            error = f"ffmpeg exited with code {result.returncode}.{detail}"
            exit_code = 1
        return MediaOutcome(
            operation=operation,
            input_path=str(input_path),
            output_path=str(output_path),
            ok=False,
            dry_run=False,
            command=display_command,
            returncode=result.returncode,
            duration_seconds=result.duration_seconds,
            error=error,
            exit_code=exit_code,
        )

    def _worker(pair: tuple[Path, Path]) -> MediaOutcome:
        outcome = _process_one(pair)
        if on_complete is not None:
            on_complete(outcome)
        return outcome

    outcomes = run_bounded_batch(
        list(zip(input_paths, output_paths, strict=True)),
        _worker,
        max_workers=concurrency,
        cancel_event=cancel,
    )
    resolved: list[MediaOutcome] = []
    for index, outcome in enumerate(outcomes):
        if outcome.error is not None:
            input_path, output_path = input_paths[index], output_paths[index]
            resolved.append(
                MediaOutcome(
                    operation=operation,
                    input_path=str(input_path),
                    output_path=str(output_path),
                    ok=False,
                    dry_run=False,
                    command=(),
                    error=redact_text(str(outcome.error)),
                    exit_code=1,
                )
            )
        elif outcome.value is not None:
            resolved.append(outcome.value)
    return resolved


def _ffmpeg_executable(ffmpeg: FFmpegAdapter, *, dry_run: bool) -> str:
    if dry_run:
        return ffmpeg.find() or ffmpeg.name
    return ffmpeg.require()


def convert_media(
    inputs: Sequence[Path],
    *,
    output_format: str,
    output: Path | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
    concurrency: int = 2,
    ffmpeg: FFmpegAdapter,
    runner: ProcessRunner,
    on_complete: Callable[[MediaOutcome], None] | None = None,
) -> list[MediaOutcome]:
    fmt = validate_format(output_format)
    validate_concurrency(concurrency)

    def default_name(input_path: Path) -> str:
        if input_path.suffix.lower() == f".{fmt}":
            return f"{input_path.stem}.converted.{fmt}"
        return f"{input_path.stem}.{fmt}"

    input_paths, output_paths = _prepare_io(inputs, output, default_name, overwrite=overwrite)
    executable = _ffmpeg_executable(ffmpeg, dry_run=dry_run)
    return _execute_batch(
        "convert",
        input_paths,
        output_paths,
        command_builder=lambda input_path, output_path: ffmpeg.convert_command(
            input_path,
            output_path,
            overwrite=overwrite,
            executable=executable,
        ),
        runner=runner,
        overwrite=overwrite,
        dry_run=dry_run,
        concurrency=concurrency,
        on_complete=on_complete,
    )


def compress_media(
    inputs: Sequence[Path],
    *,
    preset_name: str = "balanced",
    output: Path | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
    concurrency: int = 2,
    ffmpeg: FFmpegAdapter,
    runner: ProcessRunner,
    on_complete: Callable[[MediaOutcome], None] | None = None,
) -> list[MediaOutcome]:
    preset = validate_preset(preset_name)
    validate_concurrency(concurrency)
    input_paths, output_paths = _prepare_io(
        inputs,
        output,
        lambda input_path: f"{input_path.stem}.compressed.mp4",
        overwrite=overwrite,
    )
    executable = _ffmpeg_executable(ffmpeg, dry_run=dry_run)
    return _execute_batch(
        "compress",
        input_paths,
        output_paths,
        command_builder=lambda input_path, output_path: ffmpeg.compress_command(
            input_path,
            output_path,
            crf=preset.crf,
            speed=preset.speed,
            audio_bitrate=preset.audio_bitrate,
            max_height=preset.max_height,
            overwrite=overwrite,
            executable=executable,
        ),
        runner=runner,
        overwrite=overwrite,
        dry_run=dry_run,
        concurrency=concurrency,
        on_complete=on_complete,
    )


def thumbnail_media(
    inputs: Sequence[Path],
    *,
    at: str = "00:00:01",
    output: Path | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
    concurrency: int = 2,
    ffmpeg: FFmpegAdapter,
    runner: ProcessRunner,
    on_complete: Callable[[MediaOutcome], None] | None = None,
) -> list[MediaOutcome]:
    timestamp = validate_timestamp(at)
    validate_concurrency(concurrency)
    input_paths, output_paths = _prepare_io(
        inputs,
        output,
        lambda input_path: f"{input_path.stem}.thumb.jpg",
        overwrite=overwrite,
    )
    executable = _ffmpeg_executable(ffmpeg, dry_run=dry_run)
    return _execute_batch(
        "thumbnail",
        input_paths,
        output_paths,
        command_builder=lambda input_path, output_path: ffmpeg.thumbnail_command(
            input_path,
            output_path,
            at=timestamp,
            overwrite=overwrite,
            executable=executable,
        ),
        runner=runner,
        overwrite=overwrite,
        dry_run=dry_run,
        concurrency=concurrency,
        on_complete=on_complete,
    )


def extract_subtitles(
    inputs: Sequence[Path],
    *,
    stream_index: int,
    output_format: str = "srt",
    output: Path | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
    concurrency: int = 2,
    ffmpeg: FFmpegAdapter,
    runner: ProcessRunner,
    on_complete: Callable[[MediaOutcome], None] | None = None,
) -> list[MediaOutcome]:
    if stream_index < 0:
        raise UsageError("--stream must be a non-negative stream index.")
    subtitle_format = validate_subtitle_format(output_format)
    codec = SUBTITLE_CODECS[subtitle_format]
    validate_concurrency(concurrency)
    input_paths, output_paths = _prepare_io(
        inputs,
        output,
        lambda input_path: f"{input_path.stem}.s{stream_index}.{subtitle_format}",
        overwrite=overwrite,
    )
    executable = _ffmpeg_executable(ffmpeg, dry_run=dry_run)
    return _execute_batch(
        "subtitles extract",
        input_paths,
        output_paths,
        command_builder=lambda input_path, output_path: ffmpeg.extract_subtitle_command(
            input_path,
            output_path,
            stream_index=stream_index,
            codec=codec,
            overwrite=overwrite,
            executable=executable,
        ),
        runner=runner,
        overwrite=overwrite,
        dry_run=dry_run,
        concurrency=concurrency,
        on_complete=on_complete,
    )


def outcome_payload(
    operation: str,
    outcomes: Sequence[MediaOutcome],
    *,
    concurrency: int,
    dry_run: bool,
) -> dict[str, Any]:
    return {
        "operation": operation,
        "dry_run": dry_run,
        "concurrency": concurrency,
        "results": [outcome.to_dict() for outcome in outcomes],
    }


def display_outcome_command(outcome: MediaOutcome) -> str:
    return format_command(outcome.command)
