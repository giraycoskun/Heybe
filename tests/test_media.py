"""Tests for media inspection and FFmpeg processing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from heybe.core.errors import UsageError
from heybe.modules.media import service as media_service
from tests.helpers import parse_json

FFPROBE_JSON = {
    "format": {
        "format_name": "mov,mp4",
        "format_long_name": "QuickTime / MOV",
        "duration": "12.5",
        "size": "4096",
        "bit_rate": "1000000",
        "nb_streams": 3,
    },
    "streams": [
        {
            "index": 0,
            "codec_type": "video",
            "codec_name": "h264",
            "width": 1920,
            "height": 1080,
            "avg_frame_rate": "30000/1001",
            "pix_fmt": "yuv420p",
            "duration": "12.5",
            "bit_rate": "800000",
        },
        {
            "index": 1,
            "codec_type": "audio",
            "codec_name": "aac",
            "sample_rate": "48000",
            "channels": 2,
            "channel_layout": "stereo",
            "tags": {"language": "eng"},
        },
        {
            "index": 2,
            "codec_type": "subtitle",
            "codec_name": "subrip",
            "tags": {"language": "eng", "title": "English"},
            "disposition": {"default": 1},
        },
    ],
}


def _probe_script() -> str:
    payload = json.dumps(FFPROBE_JSON)
    return (
        "#!/bin/sh\n"
        'if [ "$1" = "-version" ]; then echo "ffprobe version 9.9"; exit 0; fi\n'
        f"cat <<'EOF'\n{payload}\nEOF\n"
    )


def _ffmpeg_script() -> str:
    return (
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$@" >> "$FAKE_FFMPEG_LOG"\n'
        'if [ -n "$FAKE_FFMPEG_FAIL_PATTERN" ]; then\n'
        '  case "$*" in *"$FAKE_FFMPEG_FAIL_PATTERN"*) echo \'simulated failure\' >&2; exit 3;; esac\n'
        "fi\n"
        'if [ -n "$FAKE_FFMPEG_SLEEP" ]; then sleep "$FAKE_FFMPEG_SLEEP"; fi\n'
        "for last; do :; done\n"
        "printf 'output-data' > \"$last\"\n"
        "echo 'ffmpeg stdout noise'\n"
        "exit 0\n"
    )


@pytest.fixture
def media_env(tmp_path, make_executable):
    ffprobe = make_executable("fake-ffprobe", _probe_script())
    ffmpeg = make_executable("fake-ffmpeg", _ffmpeg_script())
    log = tmp_path / "ffmpeg.log"
    env = {
        "HEYBE_TOOLS_FFPROBE": str(ffprobe),
        "HEYBE_TOOLS_FFMPEG": str(ffmpeg),
        "FAKE_FFMPEG_LOG": str(log),
    }
    return env, log, ffmpeg, ffprobe


def test_summarize_probe_parses_streams():
    summary = media_service.summarize_probe(Path("clip.mp4"), FFPROBE_JSON)
    assert summary["format"]["name"] == "mov,mp4"
    assert summary["format"]["duration_seconds"] == 12.5
    assert summary["format"]["size_bytes"] == 4096
    assert summary["format"]["stream_count"] == 3
    video, audio, subtitle = summary["streams"]
    assert video["type"] == "video"
    assert video["width"] == 1920
    assert video["fps"] == pytest.approx(29.97, abs=0.01)
    assert audio["sample_rate"] == 48000
    assert audio["channels"] == 2
    assert audio["language"] == "eng"
    assert subtitle["default"] is True
    assert subtitle["title"] == "English"


def test_validators_and_presets():
    assert media_service.validate_format(".MP4") == "mp4"
    with pytest.raises(UsageError):
        media_service.validate_format("weird")
    preset = media_service.validate_preset("small")
    assert preset.crf == 30 and preset.max_height == 720
    assert media_service.validate_preset("HIGH").name == "high"
    with pytest.raises(UsageError):
        media_service.validate_preset("ultra")
    assert media_service.validate_timestamp("5") == "5"
    assert media_service.validate_timestamp("5.5") == "5.5"
    assert media_service.validate_timestamp("00:00:05") == "00:00:05"
    assert media_service.validate_timestamp("01:02:03.5") == "01:02:03.5"
    for bad in ["-1", "1:99", "abc", "00:00:60", ""]:
        with pytest.raises(UsageError):
            media_service.validate_timestamp(bad)
    assert media_service.validate_subtitle_format("SRT") == "srt"
    with pytest.raises(UsageError):
        media_service.validate_subtitle_format("txt")
    with pytest.raises(UsageError):
        media_service.validate_concurrency(0)


def test_media_info_cli(invoke, media_env, tmp_path):
    env, _log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"data")

    result = invoke(["media", "info", str(media), "--json"], env=env)
    assert result.exit_code == 0
    payload = parse_json(result)
    assert payload["path"] == str(media)
    assert payload["format"]["duration_seconds"] == 12.5
    assert len(payload["streams"]) == 3

    human = invoke(["media", "info", str(media)], env=env)
    assert human.exit_code == 0
    assert "Media info" in human.stdout
    assert "1920x1080" in human.stdout

    missing = invoke(["media", "info", str(tmp_path / "missing.mp4")], env=env)
    assert missing.exit_code == 1

    missing_tool = invoke(
        ["media", "info", str(media)],
        env={**env, "HEYBE_TOOLS_FFPROBE": "/no/such/ffprobe"},
    )
    assert missing_tool.exit_code == 3
    assert "not found" in missing_tool.stderr


def test_media_subtitles_list_cli(invoke, media_env, tmp_path):
    env, _log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"data")

    result = invoke(["media", "subtitles", "list", str(media), "--json"], env=env)
    assert result.exit_code == 0
    payload = parse_json(result)
    assert payload["subtitle_streams"] == [
        {
            "index": 2,
            "codec": "subrip",
            "language": "eng",
            "title": "English",
            "default": True,
        }
    ]
    human = invoke(["media", "subtitles", "list", str(media)], env=env)
    assert human.exit_code == 0
    assert "Subtitle streams" in human.stdout


def test_media_subtitles_list_without_subtitles(invoke, media_env, tmp_path, monkeypatch):
    env, _log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"data")
    from heybe.integrations import ffmpeg as ffmpeg_integration

    monkeypatch.setattr(
        ffmpeg_integration.FFprobeAdapter,
        "probe",
        lambda self, path: {"format": {}, "streams": [{"index": 0, "codec_type": "video"}]},
    )
    human = invoke(["media", "subtitles", "list", str(media)], env=env)
    assert human.exit_code == 0
    assert "No subtitle streams found." in human.stdout


def test_media_convert_dry_run(invoke, media_env, tmp_path):
    env, log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "video.mov"
    media.write_bytes(b"data")

    result = invoke(
        ["media", "convert", str(media), "--format", "mp4", "--dry-run", "--json"],
        env=env,
    )
    assert result.exit_code == 0
    payload = parse_json(result)
    assert payload["dry_run"] is True
    assert payload["results"][0]["output"] == str(tmp_path / "video.mp4")
    command = payload["results"][0]["command"]
    assert command[0] == env["HEYBE_TOOLS_FFMPEG"]
    assert "-n" in command
    assert command[-1] == str(tmp_path / "video.mp4")
    assert not log.exists()
    assert not (tmp_path / "video.mp4").exists()

    human = invoke(["media", "convert", str(media), "--format", "mp4", "--dry-run"], env=env)
    assert human.exit_code == 0
    assert "video.mp4" in human.stdout


def test_media_convert_success_renames_temp_and_handles_overwrite(invoke, media_env, tmp_path):
    env, log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "video.mov"
    media.write_bytes(b"data")

    result = invoke(["media", "convert", str(media), "--format", "mp4", "--json"], env=env)
    assert result.exit_code == 0
    output = tmp_path / "video.mp4"
    assert output.read_text() == "output-data"
    assert not list(tmp_path.glob("*.partial*"))
    assert not list(tmp_path.glob(".*.partial*"))
    logged_args = log.read_text().splitlines()
    assert "-n" in logged_args
    assert any(".partial.mp4" in arg for arg in logged_args)
    payload = parse_json(result)
    assert payload["results"][0]["ok"] is True
    assert payload["results"][0]["command"][-1] == str(output)

    existing = invoke(["media", "convert", str(media), "--format", "mp4"], env=env)
    assert existing.exit_code == 2
    assert "already exists" in existing.stderr

    overwritten = invoke(
        ["media", "convert", str(media), "--format", "mp4", "--overwrite", "--json"],
        env=env,
    )
    assert overwritten.exit_code == 0
    assert "-y" in log.read_text().splitlines()

    same_format = invoke(
        ["media", "convert", str(media), "--format", "mov", "--dry-run", "--json"],
        env=env,
    )
    assert parse_json(same_format)["results"][0]["output"] == str(tmp_path / "video.converted.mov")


def test_media_convert_explicit_output_and_batch(invoke, media_env, tmp_path):
    env, _log, _ffmpeg, _ffprobe = media_env
    first = tmp_path / "a.mov"
    second = tmp_path / "b.mov"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    custom = tmp_path / "custom-out.mp4"

    single = invoke(
        ["media", "convert", str(first), "--format", "mp4", "--output", str(custom), "--json"],
        env=env,
    )
    assert single.exit_code == 0
    assert custom.exists()
    assert parse_json(single)["results"][0]["output"] == str(custom)

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    batch = invoke(
        [
            "media",
            "convert",
            str(first),
            str(second),
            "--format",
            "mp4",
            "--output",
            str(out_dir),
            "--concurrency",
            "2",
            "--json",
        ],
        env=env,
    )
    assert batch.exit_code == 0
    payload = parse_json(batch)
    assert len(payload["results"]) == 2
    assert (out_dir / "a.mp4").exists()
    assert (out_dir / "b.mp4").exists()

    bad_output = invoke(
        [
            "media",
            "convert",
            str(first),
            str(second),
            "--format",
            "mp4",
            "--output",
            str(custom),
            "--json",
        ],
        env=env,
    )
    assert bad_output.exit_code == 2
    assert "directory" in bad_output.stderr


def test_media_convert_failure_cleans_up_partial_file(invoke, media_env, tmp_path):
    env, log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "video.mov"
    media.write_bytes(b"data")
    failing = invoke(
        ["media", "convert", str(media), "--format", "mp4", "--json"],
        env={**env, "FAKE_FFMPEG_FAIL_PATTERN": "video.mov"},
    )
    assert failing.exit_code == 1
    payload = parse_json(failing)
    assert payload["results"][0]["ok"] is False
    assert "ffmpeg exited with code 3" in payload["results"][0]["error"]
    assert not (tmp_path / "video.mp4").exists()
    assert not list(tmp_path.glob("*.partial*"))
    assert log.exists()


def test_media_convert_batch_partial_failure(invoke, media_env, tmp_path):
    env, _log, _ffmpeg, _ffprobe = media_env
    good = tmp_path / "good.mov"
    bad = tmp_path / "bad.mov"
    good.write_bytes(b"g")
    bad.write_bytes(b"b")
    result = invoke(
        [
            "media",
            "convert",
            str(good),
            str(bad),
            "--format",
            "mp4",
            "--json",
        ],
        env={**env, "FAKE_FFMPEG_FAIL_PATTERN": "bad.mov"},
    )
    assert result.exit_code == 1
    payload = parse_json(result)
    statuses = {Path(item["input"]).name: item["ok"] for item in payload["results"]}
    assert statuses == {"good.mov": True, "bad.mov": False}
    assert (tmp_path / "good.mp4").exists()
    assert not (tmp_path / "bad.mp4").exists()
    assert not list(tmp_path.glob("*.partial*"))


def test_media_compress_thumbnail_and_extract(invoke, media_env, tmp_path):
    env, _log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "video.mov"
    media.write_bytes(b"data")

    compress_dry = invoke(
        ["media", "compress", str(media), "--preset", "small", "--dry-run", "--json"],
        env=env,
    )
    assert compress_dry.exit_code == 0
    cmd = parse_json(compress_dry)["results"][0]["command"]
    assert "libx264" in cmd
    assert "30" in cmd
    assert "scale=-2:'min(720,ih)'" in cmd

    compress = invoke(["media", "compress", str(media), "--preset", "balanced", "--json"], env=env)
    assert compress.exit_code == 0
    assert (tmp_path / "video.compressed.mp4").exists()

    thumbnail_dry = invoke(
        ["media", "thumbnail", str(media), "--at", "00:00:05", "--dry-run", "--json"],
        env=env,
    )
    assert thumbnail_dry.exit_code == 0
    thumb_cmd = parse_json(thumbnail_dry)["results"][0]["command"]
    assert thumb_cmd[thumb_cmd.index("-ss") + 1] == "00:00:05"
    assert thumb_cmd[thumb_cmd.index("-frames:v") + 1] == "1"

    thumbnail = invoke(
        [
            "media",
            "thumbnail",
            str(media),
            "--at",
            "2.5",
            "--output",
            str(tmp_path / "thumb.jpg"),
            "--json",
        ],
        env=env,
    )
    assert thumbnail.exit_code == 0
    assert (tmp_path / "thumb.jpg").exists()

    extract_dry = invoke(
        [
            "media",
            "subtitles",
            "extract",
            str(media),
            "--stream",
            "2",
            "--format",
            "vtt",
            "--dry-run",
            "--json",
        ],
        env=env,
    )
    assert extract_dry.exit_code == 0
    extract_payload = parse_json(extract_dry)["results"][0]
    assert extract_payload["output"] == str(tmp_path / "video.s2.vtt")
    assert "webvtt" in extract_payload["command"]
    assert "0:2" in extract_payload["command"]

    extract = invoke(
        ["media", "subtitles", "extract", str(media), "--stream", "2", "--json"],
        env=env,
    )
    assert extract.exit_code == 0
    assert (tmp_path / "video.s2.srt").exists()

    assert invoke(["media", "compress", str(media), "--preset", "nope"], env=env).exit_code == 2
    assert invoke(["media", "thumbnail", str(media), "--at", "nope"], env=env).exit_code == 2
    assert (
        invoke(["media", "subtitles", "extract", str(media), "--stream", "-1"], env=env).exit_code
        == 2
    )


def test_media_missing_tool_and_no_output_overwrite(invoke, tmp_path):
    media = tmp_path / "video.mov"
    media.write_bytes(b"data")
    missing = invoke(
        ["media", "convert", str(media), "--format", "mp4"],
        env={"HEYBE_TOOLS_FFMPEG": "/no/such/ffmpeg"},
    )
    assert missing.exit_code == 3
    assert "not found" in missing.stderr

    # Dry run with a missing binary still previews the command.
    preview = invoke(
        ["media", "convert", str(media), "--format", "mp4", "--dry-run", "--json"],
        env={"HEYBE_TOOLS_FFMPEG": "/no/such/ffmpeg"},
    )
    assert preview.exit_code == 0
    assert parse_json(preview)["results"][0]["ok"] is True


def test_media_rejects_output_equal_to_input(invoke, media_env, tmp_path):
    env, _log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "video.mp4"
    media.write_bytes(b"data")
    result = invoke(
        ["media", "convert", str(media), "--format", "mp4", "--output", str(media), "--overwrite"],
        env=env,
    )
    assert result.exit_code == 2
    assert "differ" in result.stderr


def test_media_never_overwrites_without_override_for_thumbnail(invoke, media_env, tmp_path):
    env, log, _ffmpeg, _ffprobe = media_env
    media = tmp_path / "video.mov"
    media.write_bytes(b"data")
    thumb = tmp_path / "video.thumb.jpg"
    thumb.write_text("existing")
    result = invoke(["media", "thumbnail", str(media)], env=env)
    assert result.exit_code == 2
    assert "already exists" in result.stderr
    assert not log.exists()
    assert thumb.read_text() == "existing"
