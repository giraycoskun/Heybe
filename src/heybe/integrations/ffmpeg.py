"""FFmpeg and FFprobe adapters."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from heybe.core.errors import ExternalCommandError
from heybe.integrations.base import BinaryToolAdapter

FFMPEG_INSTALL_HINT = (
    "Install FFmpeg with your system package manager "
    "(for example `brew install ffmpeg` or `sudo apt install ffmpeg`)."
)
FFPROBE_INSTALL_HINT = (
    "FFprobe is distributed with FFmpeg; install it with your system package manager."
)


class FFmpegAdapter(BinaryToolAdapter):
    """Low-level command construction for FFmpeg media operations."""

    name = "ffmpeg"
    description = "FFmpeg media conversion and processing toolkit."
    install_hint = FFMPEG_INSTALL_HINT
    version_args = ("-version",)

    def _base(self, executable: str | None, *, overwrite: bool) -> list[str]:
        exe = executable or self.require()
        return [exe, "-hide_banner", "-nostdin", "-y" if overwrite else "-n"]

    def convert_command(
        self,
        input_path: Path,
        output_path: Path,
        *,
        overwrite: bool = False,
        executable: str | None = None,
    ) -> list[str]:
        return [
            *self._base(executable, overwrite=overwrite),
            "-i",
            str(input_path),
            str(output_path),
        ]

    def compress_command(
        self,
        input_path: Path,
        output_path: Path,
        *,
        crf: int,
        speed: str,
        audio_bitrate: str,
        max_height: int | None,
        overwrite: bool = False,
        executable: str | None = None,
    ) -> list[str]:
        command = [
            *self._base(executable, overwrite=overwrite),
            "-i",
            str(input_path),
        ]
        if max_height is not None:
            command.extend(["-vf", f"scale=-2:'min({max_height},ih)'"])
        command.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                speed,
                "-crf",
                str(crf),
                "-c:a",
                "aac",
                "-b:a",
                audio_bitrate,
                "-movflags",
                "+faststart",
                str(output_path),
            ]
        )
        return command

    def thumbnail_command(
        self,
        input_path: Path,
        output_path: Path,
        *,
        at: str,
        overwrite: bool = False,
        executable: str | None = None,
    ) -> list[str]:
        return [
            *self._base(executable, overwrite=overwrite),
            "-ss",
            at,
            "-i",
            str(input_path),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(output_path),
        ]

    def extract_subtitle_command(
        self,
        input_path: Path,
        output_path: Path,
        *,
        stream_index: int,
        codec: str,
        overwrite: bool = False,
        executable: str | None = None,
    ) -> list[str]:
        return [
            *self._base(executable, overwrite=overwrite),
            "-i",
            str(input_path),
            "-map",
            f"0:{stream_index}",
            "-c:s",
            codec,
            str(output_path),
        ]


class FFprobeAdapter(BinaryToolAdapter):
    """Probe local media files and return FFprobe JSON or subtitle listings."""

    name = "ffprobe"
    description = "FFprobe media stream inspector (distributed with FFmpeg)."
    install_hint = FFPROBE_INSTALL_HINT
    version_args = ("-version",)

    def probe_command(self, input_path: Path, *, executable: str | None = None) -> list[str]:
        exe = executable or self.require()
        return [
            exe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(input_path),
        ]

    def probe(self, input_path: Path) -> dict[str, Any]:
        result = self.runner.run(
            self.probe_command(input_path),
            timeout=60.0,
            check=True,
        )
        try:
            data = json.loads(result.stdout or "{}")
        except json.JSONDecodeError as exc:
            raise ExternalCommandError(
                "ffprobe returned invalid JSON.",
                returncode=result.returncode,
            ) from exc
        if not isinstance(data, dict):
            raise ExternalCommandError(
                "ffprobe returned an unexpected JSON payload.",
                returncode=result.returncode,
            )
        return data
