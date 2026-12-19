"""Tests for spotDL playlist folders and music library synchronization."""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from heybe.core.errors import ConfigurationError, NotFoundError, ProcessCancelledError, UsageError
from heybe.core.process import ProcessRunner
from heybe.integrations.spotdl import SpotDLAdapter
from heybe.modules.music import device as music_device
from heybe.modules.music import service as music_service
from tests.helpers import parse_json

_SPOTDL_SCRIPT = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "spotdl 4.2.0"; exit 0; fi
if [ "$1" = "--help" ]; then echo "usage: spotdl"; exit 0; fi
printf 'CWD=%s\\n' "$PWD" >> "$FAKE_SPOTDL_LOG"
printf 'ARGS=' >> "$FAKE_SPOTDL_LOG"
for arg in "$@"; do printf '[%s]' "$arg" >> "$FAKE_SPOTDL_LOG"; done
printf '\\n' >> "$FAKE_SPOTDL_LOG"
if [ -n "$FAKE_SPOTDL_FAIL_PATTERN" ]; then
  case "$*" in *"$FAKE_SPOTDL_FAIL_PATTERN"*)
    echo "simulated spotdl failure: $*" >&2
    exit 3
    ;;
  esac
fi
previous=""
for arg in "$@"; do
  if [ "$previous" = "--save-file" ]; then
    printf '{"type":"sync","query":[],"songs":[]}' > "$arg"
  fi
  previous="$arg"
done
echo "spotdl sync complete"
exit 0
"""


@dataclass(frozen=True)
class MusicEnv:
    env: dict[str, str]
    log: Path
    library: Path
    cookie: Path
    spotdl: Path


@dataclass(frozen=True)
class LoggedCall:
    cwd: str
    args: list[str]


@pytest.fixture
def music_env(tmp_path: Path, make_executable: Any) -> MusicEnv:
    spotdl = make_executable("fake-spotdl", _SPOTDL_SCRIPT)
    library = tmp_path / "music"
    cookie = tmp_path / "cookies.txt"
    cookie.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    log = tmp_path / "spotdl.log"
    env = {
        "HEYBE_TOOLS_SPOTDL": str(spotdl),
        "HEYBE_MUSIC_LIBRARY": str(library),
        "HEYBE_MUSIC_COOKIE_FILE": str(cookie),
        "HEYBE_MUSIC_CONCURRENCY": "1",
        "FAKE_SPOTDL_LOG": str(log),
    }
    return MusicEnv(env=env, log=log, library=library, cookie=cookie, spotdl=spotdl)


def _read_log(log: Path) -> list[LoggedCall]:
    assert log.exists()
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) % 2 == 0
    calls: list[LoggedCall] = []
    for index in range(0, len(lines), 2):
        assert lines[index].startswith("CWD=")
        assert lines[index + 1].startswith("ARGS=")
        args = re.findall(r"\[([^\]]*)\]", lines[index + 1].removeprefix("ARGS="))
        calls.append(LoggedCall(cwd=lines[index].removeprefix("CWD="), args=args))
    return calls


def test_music_validators_cookie_and_discovery(tmp_path: Path) -> None:
    assert music_service.validate_playlist_name("  Road Trip  ") == "Road Trip"
    assert music_service.validate_playlist_name("Café Mix 2026") == "Café Mix 2026"
    for bad_name in ("", "   ", ".", "..", ".hidden", "a/b", r"a\b", "x" * 121, "a\x00b", "a\nb"):
        with pytest.raises(UsageError):
            music_service.validate_playlist_name(bad_name)

    assert (
        music_service.validate_query(" https://open.spotify.com/playlist/abc ")
        == "https://open.spotify.com/playlist/abc"
    )
    for bad_query in ("", "   ", "bad\x00query"):
        with pytest.raises(UsageError):
            music_service.validate_query(bad_query)

    cookie = tmp_path / "cookies.txt"
    cookie.write_text("# cookies\n", encoding="utf-8")
    assert music_service.resolve_cookie_file(cookie) == cookie.resolve()
    assert music_service.resolve_cookie_file("") is None
    with pytest.raises(NotFoundError):
        music_service.resolve_cookie_file(tmp_path / "missing-cookies.txt")
    with pytest.raises(UsageError):
        music_service.resolve_cookie_file(tmp_path)

    library_file = tmp_path / "not-a-directory"
    library_file.write_text("x", encoding="utf-8")
    with pytest.raises(UsageError):
        music_service.resolve_library_path(library_file)
    with pytest.raises(NotFoundError):
        music_service.require_library(tmp_path / "missing-library")

    library = tmp_path / "library"
    library.mkdir()
    assert music_service.discover_sync_targets(library) == []
    (library / "loose.mp3").write_text("audio", encoding="utf-8")
    (library / "Empty").mkdir()
    (library / "root.spotdl").write_text("{}", encoding="utf-8")
    alpha = library / "alpha" / "nested"
    alpha.mkdir(parents=True)
    (alpha / "a.spotdl").write_text("{}", encoding="utf-8")
    (alpha / "ignore.txt").write_text("x", encoding="utf-8")
    zeta = library / "zeta"
    zeta.mkdir()
    (zeta / "z.spotdl").write_text("{}", encoding="utf-8")

    targets = music_service.discover_sync_targets(library)
    assert [target.sync_file.relative_to(library).as_posix() for target in targets] == [
        "alpha/nested/a.spotdl",
        "root.spotdl",
        "zeta/z.spotdl",
    ]
    assert targets[0].playlist == "nested"
    assert targets[1].folder == library.resolve()
    assert targets[2].to_dict()["sync_file"] == str(zeta / "z.spotdl")


def test_music_create_json_human_and_args(invoke: Any, music_env: MusicEnv) -> None:
    playlist_url = "https://open.spotify.com/playlist/37i9dQZF1E8UXBoz02kGID"
    result = invoke(["music", "create", "Road Trip", playlist_url, "--json"], env=music_env.env)
    assert result.exit_code == 0, result.stderr
    payload = parse_json(result)
    assert payload["operation"] == "create"
    assert payload["library"] == str(music_env.library.resolve())
    assert payload["dry_run"] is False
    assert payload["overwrite"] is False
    assert payload["concurrency"] == 1
    assert payload["count"] == 1

    item = payload["results"][0]
    folder = music_env.library / "Road Trip"
    sync_file = folder / "Road Trip.spotdl"
    assert payload["library"] == str(music_env.library.resolve())
    assert folder.is_dir()
    assert sync_file.is_file()
    assert item["playlist"] == "Road Trip"
    assert item["folder"] == str(folder.resolve())
    assert item["sync_file"] == str(sync_file.resolve())
    assert item["ok"] is True
    assert item["returncode"] == 0
    assert item["error"] is None
    command = item["command"]
    assert command[0] == str(music_env.spotdl)
    assert command[1:3] == ["sync", playlist_url]
    assert command[command.index("--output") + 1] == "{artists} - {title}.{output-ext}"
    assert command[command.index("--audio") + 1] == "youtube-music"
    assert command[command.index("--save-file") + 1] == str(sync_file.resolve())
    assert command[command.index("--cookie-file") + 1] == "***"
    assert str(music_env.cookie.resolve()) not in result.stdout

    calls = _read_log(music_env.log)
    assert len(calls) == 1
    assert calls[0].cwd == str(folder.resolve())
    assert calls[0].args[:3] == ["sync", playlist_url, "--output"]
    assert calls[0].args[calls[0].args.index("--audio") + 1] == "youtube-music"
    assert calls[0].args[calls[0].args.index("--save-file") + 1] == str(sync_file)
    assert calls[0].args[calls[0].args.index("--cookie-file") + 1] == str(
        music_env.cookie.resolve()
    )

    human = invoke(["music", "create", "Human Mix", "playlist:chill"], env=music_env.env)
    assert human.exit_code == 0, human.stderr
    assert "Created and synced playlist 'Human Mix'" in human.stdout
    assert "spotdl sync complete" in human.stdout
    assert str(music_env.cookie.resolve()) not in human.stdout
    assert str(music_env.cookie.resolve()) not in human.stderr
    assert (music_env.library / "Human Mix" / "Human Mix.spotdl").is_file()


def test_music_create_dry_run_and_missing_tool(invoke: Any, music_env: MusicEnv) -> None:
    preview = invoke(
        ["music", "create", "Preview", "playlist:preview", "--dry-run", "--json"],
        env=music_env.env,
    )
    assert preview.exit_code == 0, preview.stderr
    payload = parse_json(preview)
    assert payload["operation"] == "create"
    assert payload["dry_run"] is True
    item = payload["results"][0]
    assert item["ok"] is True
    assert item["dry_run"] is True
    assert item["command"][0] == str(music_env.spotdl)
    assert item["command"][item["command"].index("--cookie-file") + 1] == "***"
    assert not (music_env.library / "Preview").exists()
    assert not music_env.log.exists()

    human_preview = invoke(
        [
            "music",
            "create",
            "Preview",
            "playlist:preview",
            "--dry-run",
            "--verbose",
        ],
        env=music_env.env,
    )
    assert human_preview.exit_code == 0, human_preview.stderr
    assert "[dry-run]" in human_preview.stdout
    assert "Command:" in human_preview.stderr
    assert str(music_env.cookie.resolve()) not in human_preview.stdout
    assert str(music_env.cookie.resolve()) not in human_preview.stderr
    assert not (music_env.library / "Preview").exists()
    assert not music_env.log.exists()

    missing_preview = invoke(
        ["music", "create", "Preview", "playlist:preview", "--dry-run", "--json"],
        env={**music_env.env, "HEYBE_TOOLS_SPOTDL": "/no/such/spotdl"},
    )
    assert missing_preview.exit_code == 0, missing_preview.stderr
    assert parse_json(missing_preview)["results"][0]["command"][0] == "spotdl"
    assert not (music_env.library / "Preview").exists()


def test_music_create_validation_errors_and_failure_cleanup(
    invoke: Any, music_env: MusicEnv, tmp_path: Path
) -> None:
    url = "https://open.spotify.com/playlist/abc"
    created = invoke(["music", "create", "Existing", url, "--json"], env=music_env.env)
    assert created.exit_code == 0

    duplicate = invoke(["music", "create", "Existing", url], env=music_env.env)
    assert duplicate.exit_code == 2
    assert "already exists" in duplicate.stderr
    assert len(_read_log(music_env.log)) == 1

    bad_name = invoke(["music", "create", "../escape", url], env=music_env.env)
    assert bad_name.exit_code == 2
    assert "Playlist name" in bad_name.stderr
    assert not (music_env.library.parent / "escape").exists()

    missing_tool = invoke(
        ["music", "create", "Missing Tool", url],
        env={**music_env.env, "HEYBE_TOOLS_SPOTDL": "/no/such/spotdl"},
    )
    assert missing_tool.exit_code == 3
    assert "not found" in missing_tool.stderr
    assert not (music_env.library / "Missing Tool").exists()

    missing_cookie = invoke(
        ["music", "create", "No Cookie", url],
        env={
            **music_env.env,
            "HEYBE_MUSIC_COOKIE_FILE": str(tmp_path / "missing-cookies.txt"),
        },
    )
    assert missing_cookie.exit_code == 1
    assert "does not exist" in missing_cookie.stderr
    assert not (music_env.library / "No Cookie").exists()

    failed = invoke(
        ["music", "create", "Broken", url, "--json"],
        env={**music_env.env, "FAKE_SPOTDL_FAIL_PATTERN": "Broken"},
    )
    assert failed.exit_code == 1
    payload = parse_json(failed)
    item = payload["results"][0]
    assert item["ok"] is False
    assert "spotDL exited with code 3" in item["error"]
    assert str(music_env.cookie.resolve()) not in failed.stdout
    assert str(music_env.cookie.resolve()) not in failed.stderr
    assert not (music_env.library / "Broken").exists()


def test_music_create_existing_folder_requires_approval_and_overwrites(
    invoke: Any, music_env: MusicEnv
) -> None:
    folder = music_env.library / "Existing Mix"
    nested = folder / "old"
    nested.mkdir(parents=True)
    old_track = nested / "old.mp3"
    old_track.write_bytes(b"old")
    old_notes = folder / "notes.txt"
    old_notes.write_text("old", encoding="utf-8")
    old_sync = folder / "Existing Mix.spotdl"
    old_sync.write_text("stale", encoding="utf-8")
    url = "https://open.spotify.com/playlist/abc"

    denied = invoke(
        ["music", "create", "Existing Mix", url],
        env=music_env.env,
        input="n\n",
    )
    assert denied.exit_code == 2
    assert "Overwrite" in denied.output
    assert "already exists" in denied.stderr
    assert old_track.read_bytes() == b"old"
    assert old_notes.read_text(encoding="utf-8") == "old"
    assert old_sync.read_text(encoding="utf-8") == "stale"
    assert not music_env.log.exists()

    approved = invoke(
        ["music", "create", "Existing Mix", url],
        env=music_env.env,
        input="y\n",
    )
    assert approved.exit_code == 0, approved.stderr
    assert "Overwrote and synced playlist 'Existing Mix'" in approved.stdout
    assert not nested.exists()
    assert not old_notes.exists()
    assert old_sync.is_file()
    assert old_sync.read_text(encoding="utf-8").startswith('{"type":"sync"')
    calls = _read_log(music_env.log)
    assert len(calls) == 1
    assert calls[0].cwd == str(folder.resolve())


def test_music_create_overwrite_flag_and_noninteractive_guards(
    invoke: Any, music_env: MusicEnv
) -> None:
    folder = music_env.library / "NonInteractive"
    folder.mkdir(parents=True)
    marker = folder / "marker.txt"
    marker.write_text("keep", encoding="utf-8")
    url = "https://open.spotify.com/playlist/abc"

    json_existing = invoke(
        ["music", "create", "NonInteractive", url, "--json"],
        env=music_env.env,
    )
    assert json_existing.exit_code == 2
    assert "already exists" in json_existing.stderr
    assert "remove its existing contents" not in json_existing.output
    assert marker.read_text(encoding="utf-8") == "keep"
    assert not music_env.log.exists()

    no_input = invoke(
        ["music", "create", "NonInteractive", url, "--no-input"],
        env=music_env.env,
    )
    assert no_input.exit_code == 2
    assert "already exists" in no_input.stderr
    assert "remove its existing contents" not in no_input.output
    assert marker.read_text(encoding="utf-8") == "keep"
    assert not music_env.log.exists()

    overwritten = invoke(
        ["music", "create", "NonInteractive", url, "--overwrite", "--json"],
        env=music_env.env,
    )
    assert overwritten.exit_code == 0, overwritten.stderr
    payload = parse_json(overwritten)
    assert payload["overwrite"] is True
    assert "remove its existing contents" not in overwritten.output
    assert not marker.exists()
    assert (folder / "NonInteractive.spotdl").is_file()
    assert len(_read_log(music_env.log)) == 1


def test_music_create_dry_run_existing_folder_previews_overwrite(
    invoke: Any, music_env: MusicEnv
) -> None:
    folder = music_env.library / "Preview Existing"
    folder.mkdir(parents=True)
    marker = folder / "marker.txt"
    marker.write_text("keep", encoding="utf-8")
    url = "https://open.spotify.com/playlist/abc"

    preview = invoke(
        ["music", "create", "Preview Existing", url, "--dry-run", "--json"],
        env=music_env.env,
    )
    assert preview.exit_code == 0, preview.stderr
    payload = parse_json(preview)
    assert payload["dry_run"] is True
    assert payload["overwrite"] is True
    assert payload["results"][0]["dry_run"] is True
    assert marker.read_text(encoding="utf-8") == "keep"
    assert not music_env.log.exists()

    human = invoke(
        ["music", "create", "Preview Existing", url, "--dry-run"],
        env=music_env.env,
    )
    assert human.exit_code == 0, human.stderr
    assert "[dry-run] Would overwrite playlist folder 'Preview Existing'" in human.stdout
    assert "remove its existing contents" not in human.output
    assert marker.read_text(encoding="utf-8") == "keep"
    assert not music_env.log.exists()


def test_music_create_rejects_existing_file_or_symlink_even_with_overwrite(
    invoke: Any, music_env: MusicEnv, tmp_path: Path
) -> None:
    music_env.library.mkdir(parents=True, exist_ok=True)
    blocker = music_env.library / "NotAFolder"
    blocker.write_text("keep", encoding="utf-8")
    url = "https://open.spotify.com/playlist/abc"

    file_result = invoke(
        ["music", "create", "NotAFolder", url, "--overwrite", "--json"],
        env=music_env.env,
    )
    assert file_result.exit_code == 2
    assert "not a directory" in file_result.stderr
    assert blocker.read_text(encoding="utf-8") == "keep"
    assert not music_env.log.exists()

    target = tmp_path / "linked-playlist"
    target.mkdir()
    keep = target / "keep.mp3"
    keep.write_bytes(b"keep")
    link = music_env.library / "Linked"
    link.symlink_to(target, target_is_directory=True)
    link_result = invoke(
        ["music", "create", "Linked", url, "--overwrite"],
        env=music_env.env,
    )
    assert link_result.exit_code == 2
    assert "symbolic link" in link_result.stderr
    assert link.is_symlink()
    assert keep.read_bytes() == b"keep"
    assert not music_env.log.exists()


def test_music_create_service_overwrite_and_dry_run(music_env: MusicEnv, tmp_path: Path) -> None:
    import os

    from heybe.core.process import ProcessRunner
    from heybe.integrations.spotdl import SpotDLAdapter

    library = tmp_path / "service-library"
    folder = library / "Mix"
    folder.mkdir(parents=True)
    old = folder / "old.txt"
    old.write_text("old", encoding="utf-8")
    runner = ProcessRunner(base_env={**os.environ, **music_env.env})
    spotdl = SpotDLAdapter(runner=runner, path_override=str(music_env.spotdl))

    plan = music_service.prepare_create_playlist(
        "Mix",
        "playlist:mix",
        library=library,
        spotdl=spotdl,
    )
    assert plan.folder_exists is True
    with pytest.raises(music_service.PlaylistFolderExistsError):
        music_service.create_playlist(
            "Mix",
            "playlist:mix",
            library=library,
            spotdl=spotdl,
            runner=runner,
        )
    assert old.exists()

    preview = music_service.create_playlist(
        "Mix",
        "playlist:mix",
        library=library,
        spotdl=spotdl,
        runner=runner,
        dry_run=True,
    )
    assert preview.overwrite is True
    assert preview.to_dict()["overwrite"] is True
    assert old.exists()

    report = music_service.create_playlist(
        "Mix",
        "playlist:mix",
        library=library,
        spotdl=spotdl,
        runner=runner,
        overwrite=True,
    )
    assert report.overwrite is True
    assert report.results[0].ok is True
    assert not old.exists()
    assert (folder / "Mix.spotdl").is_file()


def test_music_sync_single_cli_overrides_and_multiple_files(
    invoke: Any, music_env: MusicEnv, tmp_path: Path
) -> None:
    alt_library = tmp_path / "alt-music"
    folder = alt_library / "Playlist"
    folder.mkdir(parents=True)
    first = folder / "first.spotdl"
    second = folder / "second.spotdl"
    first.write_text("{}", encoding="utf-8")
    second.write_text("{}", encoding="utf-8")
    custom_cookie = tmp_path / "custom-cookies.txt"
    custom_cookie.write_text("# custom cookies\n", encoding="utf-8")

    result = invoke(
        [
            "music",
            "sync",
            "Playlist",
            "--library",
            str(alt_library),
            "--cookie-file",
            str(custom_cookie),
            "--json",
        ],
        env=music_env.env,
    )
    assert result.exit_code == 0, result.stderr
    payload = parse_json(result)
    assert payload["operation"] == "sync"
    assert payload["library"] == str(alt_library.resolve())
    assert payload["count"] == 2
    assert [item["sync_file"] for item in payload["results"]] == [str(first), str(second)]
    assert all(item["ok"] for item in payload["results"])
    for item in payload["results"]:
        command = item["command"]
        assert command[0] == str(music_env.spotdl)
        assert command[1] == "sync"
        assert "--save-file" not in command
        assert command[command.index("--output") + 1] == "{artists} - {title}.{output-ext}"
        assert command[command.index("--audio") + 1] == "youtube-music"
        assert command[command.index("--cookie-file") + 1] == "***"
    assert str(custom_cookie.resolve()) not in result.stdout

    calls = _read_log(music_env.log)
    assert len(calls) == 2
    assert [call.cwd for call in calls] == [str(folder), str(folder)]
    assert [call.args[1] for call in calls] == [str(first), str(second)]
    assert [call.args[call.args.index("--cookie-file") + 1] for call in calls] == [
        str(custom_cookie.resolve()),
        str(custom_cookie.resolve()),
    ]


def test_music_sync_streams_output_and_redacts_cookie(invoke: Any, music_env: MusicEnv) -> None:
    folder = music_env.library / "Mix"
    folder.mkdir(parents=True)
    (folder / "Mix.spotdl").write_text("{}", encoding="utf-8")

    human = invoke(["music", "sync", "Mix"], env=music_env.env)
    assert human.exit_code == 0, human.stderr
    assert "spotdl sync complete" in human.stdout
    assert "Synced playlist 'Mix'" in human.stdout
    assert str(music_env.cookie.resolve()) not in human.stdout
    assert str(music_env.cookie.resolve()) not in human.stderr

    failed = invoke(
        ["music", "sync", "Mix"],
        env={**music_env.env, "FAKE_SPOTDL_FAIL_PATTERN": "Mix"},
    )
    assert failed.exit_code == 1
    assert "simulated spotdl failure" in failed.stderr
    assert "Playlist 'Mix' failed" in failed.stderr
    assert str(music_env.cookie.resolve()) not in failed.stdout
    assert str(music_env.cookie.resolve()) not in failed.stderr


def test_music_sync_errors(invoke: Any, music_env: MusicEnv) -> None:
    music_env.library.mkdir()
    empty = music_env.library / "Empty"
    empty.mkdir()

    bad_name = invoke(["music", "sync", "../evil"], env=music_env.env)
    assert bad_name.exit_code == 2
    assert "Playlist name" in bad_name.stderr

    missing = invoke(["music", "sync", "Missing"], env=music_env.env)
    assert missing.exit_code == 1
    assert "does not exist" in missing.stderr

    empty_result = invoke(["music", "sync", "Empty"], env=music_env.env)
    assert empty_result.exit_code == 1
    assert "No .spotdl sync file" in empty_result.stderr

    folder = music_env.library / "Playlist"
    folder.mkdir()
    (folder / "Playlist.spotdl").write_text("{}", encoding="utf-8")
    missing_tool = invoke(
        ["music", "sync", "Playlist"],
        env={**music_env.env, "HEYBE_TOOLS_SPOTDL": "/no/such/spotdl"},
    )
    assert missing_tool.exit_code == 3
    assert "not found" in missing_tool.stderr


def test_music_sync_all_discovers_and_syncs_library(invoke: Any, music_env: MusicEnv) -> None:
    alpha = music_env.library / "Alpha"
    alpha.mkdir(parents=True)
    alpha_file = alpha / "Alpha.spotdl"
    alpha_file.write_text("{}", encoding="utf-8")
    beta = music_env.library / "Nested" / "Beta"
    beta.mkdir(parents=True)
    beta_file = beta / "Beta.spotdl"
    beta_file.write_text("{}", encoding="utf-8")
    (music_env.library / "Nested" / "notes.txt").write_text("ignore", encoding="utf-8")

    dry_run = invoke(["music", "sync-all", "--dry-run", "--json"], env=music_env.env)
    assert dry_run.exit_code == 0, dry_run.stderr
    dry_payload = parse_json(dry_run)
    assert dry_payload["operation"] == "sync-all"
    assert dry_payload["dry_run"] is True
    assert dry_payload["count"] == 2
    assert [item["sync_file"] for item in dry_payload["results"]] == [
        str(alpha_file),
        str(beta_file),
    ]
    assert all(item["ok"] and item["dry_run"] for item in dry_payload["results"])
    assert not music_env.log.exists()

    synced = invoke(["music", "sync-all", "--json"], env=music_env.env)
    assert synced.exit_code == 0, synced.stderr
    payload = parse_json(synced)
    assert payload["count"] == 2
    assert [item["playlist"] for item in payload["results"]] == ["Alpha", "Beta"]
    assert all(item["ok"] for item in payload["results"])
    assert str(music_env.cookie.resolve()) not in synced.stdout

    calls = _read_log(music_env.log)
    assert len(calls) == 2
    assert [call.cwd for call in calls] == [str(alpha), str(beta)]
    assert [call.args[1] for call in calls] == [str(alpha_file), str(beta_file)]

    music_env.log.unlink()
    partial = invoke(
        ["music", "sync-all", "--json"],
        env={**music_env.env, "FAKE_SPOTDL_FAIL_PATTERN": "Beta"},
    )
    assert partial.exit_code == 1
    partial_payload = parse_json(partial)
    statuses = {item["playlist"]: item["ok"] for item in partial_payload["results"]}
    assert statuses == {"Alpha": True, "Beta": False}
    assert "music sync(s) failed" in partial.stderr
    assert str(music_env.cookie.resolve()) not in partial.stdout
    assert str(music_env.cookie.resolve()) not in partial.stderr
    assert len(_read_log(music_env.log)) == 2


def test_music_sync_reports_progress_callbacks(music_env: MusicEnv, tmp_path: Path) -> None:
    import os

    from heybe.core.process import ProcessRunner
    from heybe.integrations.spotdl import SpotDLAdapter

    alpha = music_env.library / "Alpha"
    alpha.mkdir(parents=True)
    (alpha / "Alpha.spotdl").write_text("{}", encoding="utf-8")
    beta = music_env.library / "Beta"
    beta.mkdir(parents=True)
    (beta / "Beta.spotdl").write_text("{}", encoding="utf-8")

    runner = ProcessRunner(base_env={**os.environ, **music_env.env})
    spotdl = SpotDLAdapter(runner=runner, path_override=str(music_env.spotdl))

    totals: list[int] = []
    completed: list[str] = []
    report = music_service.sync_library(
        library=music_env.library,
        spotdl=spotdl,
        runner=runner,
        concurrency=1,
        on_total=totals.append,
        on_complete=lambda result: completed.append(result.playlist),
    )
    assert report.operation == "sync-all"
    assert report.concurrency == 1
    assert totals == [2]
    assert completed == ["Alpha", "Beta"]
    assert [item.playlist for item in report.results] == ["Alpha", "Beta"]

    mix = music_env.library / "Mix"
    mix.mkdir()
    (mix / "first.spotdl").write_text("{}", encoding="utf-8")
    (mix / "second.spotdl").write_text("{}", encoding="utf-8")
    playlist_totals: list[int] = []
    playlist_completed: list[str] = []
    single = music_service.sync_playlist(
        "Mix",
        library=music_env.library,
        spotdl=spotdl,
        runner=runner,
        on_total=playlist_totals.append,
        on_complete=lambda result: playlist_completed.append(result.sync_file),
    )
    assert playlist_totals == [2]
    assert playlist_completed == [str(mix / "first.spotdl"), str(mix / "second.spotdl")]
    assert single.results[0].ok is True

    empty_library = tmp_path / "empty-library"
    empty_library.mkdir()
    empty_totals: list[int] = []
    empty = music_service.sync_library(
        library=empty_library,
        spotdl=spotdl,
        runner=runner,
        on_total=empty_totals.append,
    )
    assert empty.results == ()
    assert empty_totals == [0]

    create_library = tmp_path / "create-library"
    create_totals: list[int] = []
    created: list[str] = []
    create = music_service.create_playlist(
        "Fresh",
        "playlist:fresh",
        library=create_library,
        spotdl=spotdl,
        runner=runner,
        on_total=create_totals.append,
        on_complete=lambda result: created.append(result.playlist),
    )
    assert create_totals == [1]
    assert created == ["Fresh"]
    assert create.results[0].ok is True


def test_music_sync_library_bounds_concurrency_and_serializes_shared_folders(
    music_env: MusicEnv, monkeypatch: Any
) -> None:
    alpha = music_env.library / "Alpha"
    alpha.mkdir(parents=True)
    for name in ("a1", "a2"):
        (alpha / f"{name}.spotdl").write_text("{}", encoding="utf-8")
    beta = music_env.library / "Beta"
    beta.mkdir(parents=True)
    (beta / "b1.spotdl").write_text("{}", encoding="utf-8")
    gamma = music_env.library / "Gamma"
    gamma.mkdir(parents=True)
    (gamma / "g1.spotdl").write_text("{}", encoding="utf-8")

    lock = threading.Lock()
    barrier = threading.Barrier(2, timeout=2)
    active = 0
    peak = 0
    folder_active: dict[Path, int] = {}
    folder_peak: dict[Path, int] = {}
    completed: list[str] = []

    def fake_run(target: Any, **kwargs: Any) -> music_service.SyncResult:
        nonlocal active, peak
        folder = target.folder
        with lock:
            active += 1
            peak = max(peak, active)
            folder_active[folder] = folder_active.get(folder, 0) + 1
            folder_peak[folder] = max(folder_peak.get(folder, 0), folder_active[folder])
        if target.sync_file.name in {"a1.spotdl", "b1.spotdl"}:
            barrier.wait()
        try:
            threading.Event().wait(0.03)
        finally:
            with lock:
                active -= 1
                folder_active[folder] -= 1
        return music_service.SyncResult(
            playlist=target.playlist,
            folder=str(target.folder),
            sync_file=str(target.sync_file),
            ok=True,
            dry_run=bool(kwargs.get("dry_run")),
            command=("spotdl", "sync"),
        )

    monkeypatch.setattr(music_service, "_spotdl_executable", lambda *args, **kwargs: "spotdl")
    monkeypatch.setattr(music_service, "_run_sync_target", fake_run)
    runner = ProcessRunner(base_env={})
    spotdl = SpotDLAdapter(runner=runner, path_override="/tmp/fake-spotdl")
    totals: list[int] = []
    report = music_service.sync_library(
        library=music_env.library,
        spotdl=spotdl,
        runner=runner,
        concurrency=2,
        on_total=totals.append,
        on_complete=lambda result: completed.append(result.sync_file),
    )

    expected = [str(path) for path in sorted(music_env.library.rglob("*.spotdl"))]
    assert totals == [4]
    assert peak == 2
    assert all(count == 1 for count in folder_peak.values())
    assert report.concurrency == 2
    assert [result.sync_file for result in report.results] == expected
    assert sorted(completed) == expected

    with pytest.raises(UsageError):
        music_service.sync_library(
            library=music_env.library,
            spotdl=spotdl,
            runner=runner,
            concurrency=0,
        )


def test_music_sync_all_empty_and_missing_library(
    invoke: Any, music_env: MusicEnv, tmp_path: Path
) -> None:
    empty_library = tmp_path / "empty-music"
    empty_library.mkdir()
    empty_json = invoke(
        [
            "music",
            "sync-all",
            "--library",
            str(empty_library),
            "--json",
        ],
        env=music_env.env,
    )
    assert empty_json.exit_code == 0, empty_json.stderr
    payload = parse_json(empty_json)
    assert payload["count"] == 0
    assert payload["results"] == []

    empty_human = invoke(
        ["music", "sync-all", "--library", str(empty_library)],
        env=music_env.env,
    )
    assert empty_human.exit_code == 0, empty_human.stderr
    assert "No .spotdl sync files found" in empty_human.stdout

    missing_library = invoke(
        ["music", "sync-all", "--library", str(tmp_path / "missing-library")],
        env=music_env.env,
    )
    assert missing_library.exit_code == 1
    assert "does not exist" in missing_library.stderr

    library_file = tmp_path / "library-file"
    library_file.write_text("x", encoding="utf-8")
    not_dir = invoke(
        ["music", "sync-all", "--library", str(library_file)],
        env=music_env.env,
    )
    assert not_dir.exit_code == 2
    assert "not a directory" in not_dir.stderr


def test_device_validation_and_helpers(tmp_path: Path) -> None:
    assert music_device.validate_device_folder_name("  Heybe  ") == "Heybe"
    assert music_device.validate_device_folder_name("Café Mix") == "Café Mix"
    for bad_name in ("", "   ", ".", "..", ".hidden", "a/b", r"a\b", "x" * 121, "a\nb"):
        with pytest.raises(UsageError):
            music_device.validate_device_folder_name(bad_name)

    device = tmp_path / "Shokz"
    device.mkdir()
    assert music_device.resolve_device_path(device) == device.resolve()
    assert music_device.resolve_device_path(str(device)) == device.resolve()
    with pytest.raises(ConfigurationError) as exc_info:
        music_device.resolve_device_path(None)
    assert "music.device_path" in (exc_info.value.hint or "")
    with pytest.raises(ConfigurationError):
        music_device.resolve_device_path("   ")
    with pytest.raises(UsageError):
        music_device.resolve_device_path("bad\x00path")
    with pytest.raises(NotFoundError):
        music_device.resolve_device_path(tmp_path / "missing-device")
    not_dir = tmp_path / "not-a-device"
    not_dir.write_text("x", encoding="utf-8")
    with pytest.raises(UsageError):
        music_device.resolve_device_path(not_dir)

    library = tmp_path / "library"
    library.mkdir()
    with pytest.raises(UsageError) as overlap:
        music_device.sync_device(library=library, device_path=library)
    assert "must not overlap" in overlap.value.message
    with pytest.raises(UsageError):
        music_device.sync_device(
            library=library,
            device_path=tmp_path,
            device_folder="library",
        )


def test_music_sync_device_mirrors_playlist_folders_and_reports_json(
    invoke: Any, music_env: MusicEnv, tmp_path: Path
) -> None:
    library = music_env.library
    road = library / "Road Trip"
    road.mkdir(parents=True)
    (road / "Road Trip.spotdl").write_text("{}", encoding="utf-8")
    (road / "Artist - One.mp3").write_bytes(b"one")
    (road / "Artist - Two.FLAC").write_bytes(b"two")
    (road / "notes.txt").write_text("ignore", encoding="utf-8")
    (road / ".hidden.mp3").write_bytes(b"hidden")
    (road / "cover.jpg").write_bytes(b"jpg")
    outside_audio = tmp_path / "outside.mp3"
    outside_audio.write_bytes(b"linked")
    (road / "Linked.mp3").symlink_to(outside_audio)

    chill = library / "Nested" / "Chill"
    chill.mkdir(parents=True)
    (chill / "Chill.spotdl").write_text("{}", encoding="utf-8")
    (chill / "Second.spotdl").write_text("{}", encoding="utf-8")
    (chill / "Chill - Song.m4a").write_bytes(b"chill")

    empty = library / "Empty"
    empty.mkdir()
    (empty / "Empty.spotdl").write_text("{}", encoding="utf-8")

    device = tmp_path / "shokz"
    device.mkdir()
    target = device.resolve() / "Heybe"

    dry = invoke(
        ["music", "sync-device", "--device", str(device), "--dry-run", "--json"],
        env=music_env.env,
    )
    assert dry.exit_code == 0, dry.stderr
    payload = parse_json(dry)
    assert payload["operation"] == "sync-device"
    assert payload["library"] == str(library.resolve())
    assert payload["device"] == str(device.resolve())
    assert payload["device_folder"] == "Heybe"
    assert payload["target"] == str(target)
    assert payload["dry_run"] is True
    assert payload["delete"] is False
    assert payload["concurrency"] == 1
    assert payload["count"] == 3
    assert payload["playlists"] == ["Empty", "Nested/Chill", "Road Trip"]
    assert payload["file_count"] == 4
    assert payload["copied"] == 3
    assert payload["updated"] == 0
    assert payload["skipped"] == 0
    assert payload["deleted"] == 0
    assert payload["folders_created"] == 1
    assert payload["failed"] == 0
    assert payload["bytes_copied"] == 0
    assert [item["relative_path"] for item in payload["results"]] == [
        "Empty",
        "Nested/Chill/Chill - Song.m4a",
        "Road Trip/Artist - One.mp3",
        "Road Trip/Artist - Two.FLAC",
    ]
    assert [item["action"] for item in payload["results"]] == [
        "mkdir",
        "copy",
        "copy",
        "copy",
    ]
    assert payload["results"][0]["ok"] is True
    assert payload["results"][0]["destination"] == str(target / "Empty")
    assert not target.exists()

    human_dry = invoke(
        ["music", "sync-device", "--device", str(device), "--dry-run"],
        env=music_env.env,
    )
    assert human_dry.exit_code == 0, human_dry.stderr
    assert f"[dry-run] Would create folder Empty -> {target / 'Empty'}" in human_dry.stdout
    assert "[dry-run] Would copy Nested/Chill/Chill - Song.m4a -> " in human_dry.stdout
    assert "[dry-run] 3 playlist(s) at " in human_dry.stdout
    assert "3 to copy" in human_dry.stdout
    assert "1 folder(s) to create" in human_dry.stdout
    assert not target.exists()

    synced = invoke(
        ["music", "sync-device", "--device", str(device), "--json"],
        env=music_env.env,
    )
    assert synced.exit_code == 0, synced.stderr
    payload = parse_json(synced)
    assert payload["dry_run"] is False
    assert payload["copied"] == 3
    assert payload["folders_created"] == 1
    assert payload["file_count"] == 4
    assert payload["bytes_copied"] == 11
    assert payload["results"][0]["action"] == "mkdir"
    assert payload["results"][0]["ok"] is True
    assert (target / "Road Trip" / "Artist - One.mp3").read_bytes() == b"one"
    assert (target / "Road Trip" / "Artist - Two.FLAC").read_bytes() == b"two"
    assert (target / "Nested" / "Chill" / "Chill - Song.m4a").read_bytes() == b"chill"
    assert (target / "Empty").is_dir()
    assert not (target / "Road Trip" / "notes.txt").exists()
    assert not (target / "Road Trip" / ".hidden.mp3").exists()
    assert not (target / "Road Trip" / "Linked.mp3").exists()
    assert not (target / "Road Trip" / "cover.jpg").exists()
    assert not list(target.rglob("*.spotdl"))
    assert [
        path for path in target.rglob(".heybe-*") if path.name != music_device.DEVICE_CACHE_FILENAME
    ] == []

    up_to_date = invoke(
        ["music", "sync-device", "--device", str(device)],
        env=music_env.env,
    )
    assert up_to_date.exit_code == 0, up_to_date.stderr
    assert "Device is up to date: 3 playlist(s), 3 file(s)" in up_to_date.stdout

    (road / "Artist - One.mp3").write_bytes(b"one-updated-longer")
    (road / "Artist - Three.wav").write_bytes(b"wav")
    changed = invoke(
        ["music", "sync-device", "--device", str(device), "--json"],
        env=music_env.env,
    )
    assert changed.exit_code == 0, changed.stderr
    changed_payload = parse_json(changed)
    assert changed_payload["copied"] == 1
    assert changed_payload["updated"] == 1
    assert changed_payload["skipped"] == 2
    assert changed_payload["bytes_copied"] == len(b"one-updated-longer") + len(b"wav")
    actions = {item["relative_path"]: item["action"] for item in changed_payload["results"]}
    assert actions == {
        "Nested/Chill/Chill - Song.m4a": "skip",
        "Road Trip/Artist - One.mp3": "update",
        "Road Trip/Artist - Three.wav": "copy",
        "Road Trip/Artist - Two.FLAC": "skip",
    }
    assert (target / "Road Trip" / "Artist - One.mp3").read_bytes() == b"one-updated-longer"
    assert (target / "Road Trip" / "Artist - Three.wav").read_bytes() == b"wav"


def test_music_sync_device_delete_dry_run_and_prunes_stale_files(
    invoke: Any, music_env: MusicEnv, tmp_path: Path
) -> None:
    library = music_env.library
    road = library / "Road Trip"
    road.mkdir(parents=True)
    (road / "Road Trip.spotdl").write_text("{}", encoding="utf-8")
    (road / "Artist - One.mp3").write_bytes(b"one")
    (road / "Artist - Two.mp3").write_bytes(b"two")
    chill = library / "Chill"
    chill.mkdir()
    (chill / "Chill.spotdl").write_text("{}", encoding="utf-8")
    (chill / "Chill - Song.mp3").write_bytes(b"chill")

    device = tmp_path / "shokz"
    device.mkdir()
    target = device.resolve() / "Heybe"
    outside = device / "Outside.mp3"
    outside.write_bytes(b"outside")
    initial = invoke(
        ["music", "sync-device", "--device", str(device), "--json"],
        env=music_env.env,
    )
    assert initial.exit_code == 0, initial.stderr
    initial_payload = parse_json(initial)
    assert initial_payload["copied"] == 3
    assert initial_payload["folders_created"] == 0

    (road / "Artist - Two.mp3").unlink()
    shutil.rmtree(chill)
    extra = target / "Extra" / "Old.mp3"
    extra.parent.mkdir(parents=True)
    extra.write_bytes(b"old")
    nested_stale = target / "Nested" / "Old" / "Gone.mp3"
    nested_stale.parent.mkdir(parents=True)
    nested_stale.write_bytes(b"gone")

    dry = invoke(
        ["music", "sync-device", "--device", str(device), "--delete", "--dry-run", "--json"],
        env=music_env.env,
    )
    assert dry.exit_code == 0, dry.stderr
    dry_payload = parse_json(dry)
    assert dry_payload["dry_run"] is True
    assert dry_payload["delete"] is True
    assert dry_payload["count"] == 1
    assert dry_payload["playlists"] == ["Road Trip"]
    assert dry_payload["copied"] == 0
    assert dry_payload["updated"] == 0
    assert dry_payload["skipped"] == 1
    assert dry_payload["deleted"] == 4
    assert dry_payload["bytes_copied"] == 0
    assert (target / "Road Trip" / "Artist - Two.mp3").exists()
    assert (target / "Chill" / "Chill - Song.mp3").exists()
    assert extra.exists()
    assert nested_stale.exists()

    human_dry = invoke(
        ["music", "sync-device", "--device", str(device), "--delete", "--dry-run"],
        env=music_env.env,
    )
    assert human_dry.exit_code == 0, human_dry.stderr
    assert "[dry-run] Would delete Chill/Chill - Song.mp3" in human_dry.stdout
    assert "[dry-run] Would delete Extra/Old.mp3" in human_dry.stdout
    assert "[dry-run] Would delete Nested/Old/Gone.mp3" in human_dry.stdout
    assert "4 to delete" in human_dry.stdout

    pruned = invoke(
        ["music", "sync-device", "--device", str(device), "--delete", "--json"],
        env=music_env.env,
    )
    assert pruned.exit_code == 0, pruned.stderr
    payload = parse_json(pruned)
    assert payload["skipped"] == 1
    assert payload["deleted"] == 4
    assert payload["failed"] == 0
    assert (target / "Road Trip" / "Artist - One.mp3").exists()
    assert not (target / "Road Trip" / "Artist - Two.mp3").exists()
    assert not (target / "Chill").exists()
    assert not (target / "Extra").exists()
    assert not (target / "Nested").exists()
    assert outside.exists()

    again = invoke(
        ["music", "sync-device", "--device", str(device), "--delete", "--json"],
        env=music_env.env,
    )
    assert again.exit_code == 0, again.stderr
    assert parse_json(again)["deleted"] == 0
    assert parse_json(again)["skipped"] == 1


def test_music_sync_device_config_env_and_cli_precedence(invoke: Any, tmp_path: Path) -> None:
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (mix / "Mix - Song.mp3").write_bytes(b"mix")
    config = tmp_path / "config.toml"
    device_toml = tmp_path / "device-toml"
    device_env = tmp_path / "device-env"
    device_cli = tmp_path / "device-cli"
    for device in (device_toml, device_env, device_cli):
        device.mkdir()
    config.write_text(
        f"[music]\nlibrary = {str(library)!r}\ndevice_path = {str(device_toml)!r}\n"
        "device_folder = 'FromToml'\nconcurrency = 3\n",
        encoding="utf-8",
    )

    from_toml = invoke(["music", "sync-device", "--config", str(config), "--json"])
    assert from_toml.exit_code == 0, from_toml.stderr
    payload = parse_json(from_toml)
    assert payload["device"] == str(device_toml.resolve())
    assert payload["device_folder"] == "FromToml"
    assert payload["target"] == str(device_toml.resolve() / "FromToml")
    assert payload["concurrency"] == 3
    assert (device_toml / "FromToml" / "Mix" / "Mix - Song.mp3").exists()

    from_env = invoke(
        ["music", "sync-device", "--config", str(config), "--json"],
        env={
            "HEYBE_MUSIC_DEVICE_PATH": str(device_env),
            "HEYBE_MUSIC_DEVICE_FOLDER": "FromEnv",
            "HEYBE_MUSIC_CONCURRENCY": "4",
        },
    )
    assert from_env.exit_code == 0, from_env.stderr
    payload = parse_json(from_env)
    assert payload["device"] == str(device_env.resolve())
    assert payload["device_folder"] == "FromEnv"
    assert payload["target"] == str(device_env.resolve() / "FromEnv")
    assert payload["concurrency"] == 4
    assert (device_env / "FromEnv" / "Mix" / "Mix - Song.mp3").exists()

    from_cli = invoke(
        [
            "music",
            "sync-device",
            "--config",
            str(config),
            "--device",
            str(device_cli),
            "--device-folder",
            "FromCli",
            "--concurrency",
            "2",
            "--json",
        ],
        env={
            "HEYBE_MUSIC_DEVICE_PATH": str(device_env),
            "HEYBE_MUSIC_DEVICE_FOLDER": "FromEnv",
            "HEYBE_MUSIC_CONCURRENCY": "4",
        },
    )
    assert from_cli.exit_code == 0, from_cli.stderr
    payload = parse_json(from_cli)
    assert payload["device"] == str(device_cli.resolve())
    assert payload["device_folder"] == "FromCli"
    assert payload["target"] == str(device_cli.resolve() / "FromCli")
    assert payload["concurrency"] == 2
    assert (device_cli / "FromCli" / "Mix" / "Mix - Song.mp3").exists()


def test_music_sync_device_validation_errors_and_empty_library(
    invoke: Any, music_env: MusicEnv, tmp_path: Path
) -> None:
    music_env.library.mkdir(parents=True, exist_ok=True)
    missing_config = invoke(["music", "sync-device"], env=music_env.env)
    assert missing_config.exit_code == 2
    assert "Music device path is not configured" in missing_config.stderr
    assert "music.device_path" in missing_config.stderr

    missing_path = invoke(
        ["music", "sync-device", "--device", str(tmp_path / "missing-device")],
        env=music_env.env,
    )
    assert missing_path.exit_code == 1
    assert "does not exist" in missing_path.stderr

    not_dir = tmp_path / "device-file"
    not_dir.write_text("x", encoding="utf-8")
    invalid_device = invoke(
        ["music", "sync-device", "--device", str(not_dir)],
        env=music_env.env,
    )
    assert invalid_device.exit_code == 2
    assert "not a directory" in invalid_device.stderr

    device = tmp_path / "device"
    device.mkdir()
    invalid_folder = invoke(
        ["music", "sync-device", "--device", str(device), "--device-folder", "../escape"],
        env=music_env.env,
    )
    assert invalid_folder.exit_code == 2
    assert "Device folder name" in invalid_folder.stderr

    music_env.library.mkdir(parents=True, exist_ok=True)
    overlap = invoke(
        ["music", "sync-device", "--device", str(music_env.library)],
        env=music_env.env,
    )
    assert overlap.exit_code == 2
    assert "must not overlap" in overlap.stderr

    missing_library = invoke(
        [
            "music",
            "sync-device",
            "--library",
            str(tmp_path / "missing-library"),
            "--device",
            str(device),
        ],
        env=music_env.env,
    )
    assert missing_library.exit_code == 1
    assert "does not exist" in missing_library.stderr

    empty_library = tmp_path / "empty-library"
    empty_library.mkdir()
    empty_json = invoke(
        [
            "music",
            "sync-device",
            "--library",
            str(empty_library),
            "--device",
            str(device),
            "--json",
        ],
        env=music_env.env,
    )
    assert empty_json.exit_code == 0, empty_json.stderr
    payload = parse_json(empty_json)
    assert payload["count"] == 0
    assert payload["playlists"] == []
    assert payload["file_count"] == 0
    assert payload["results"] == []
    assert payload["copied"] == 0

    empty_human = invoke(
        [
            "music",
            "sync-device",
            "--library",
            str(empty_library),
            "--device",
            str(device),
        ],
        env=music_env.env,
    )
    assert empty_human.exit_code == 0, empty_human.stderr
    assert "No .spotdl sync files found" in empty_human.stdout
    assert not (device / "Heybe").exists()


def test_device_sync_bounds_concurrency_and_reports_progress(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    playlist = library / "Mix"
    playlist.mkdir(parents=True)
    (playlist / "Mix.spotdl").write_text("{}", encoding="utf-8")
    for index in range(4):
        (playlist / f"{index}.mp3").write_bytes(f"song-{index}".encode())
    device = tmp_path / "device"
    device.mkdir()

    original_copy = music_device._copy_device_file
    lock = threading.Lock()
    active = 0
    peak = 0

    def slow_copy(
        task: Any,
        *,
        dry_run: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> music_device.DeviceFileResult:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            time.sleep(0.04)
            return original_copy(task, dry_run=dry_run, cancel_event=cancel_event)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(music_device, "_copy_device_file", slow_copy)
    totals: list[int] = []
    completed: list[str] = []
    report = music_device.sync_device(
        library=library,
        device_path=device,
        concurrency=2,
        on_total=totals.append,
        on_complete=lambda result: completed.append(result.relative_path),
    )
    assert peak == 2
    assert report.copied == 4
    assert report.failed == 0
    assert totals == [4]
    assert sorted(completed) == [
        "Mix/0.mp3",
        "Mix/1.mp3",
        "Mix/2.mp3",
        "Mix/3.mp3",
    ]
    assert [result.relative_path for result in report.results] == [
        "Mix/0.mp3",
        "Mix/1.mp3",
        "Mix/2.mp3",
        "Mix/3.mp3",
    ]

    with pytest.raises(UsageError):
        music_device.sync_device(library=library, device_path=device, concurrency=0)


def test_music_sync_device_continues_after_copy_failure(
    invoke: Any, music_env: MusicEnv, tmp_path: Path, monkeypatch: Any
) -> None:
    playlist = music_env.library / "Mix"
    playlist.mkdir(parents=True)
    (playlist / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (playlist / "Good.mp3").write_bytes(b"good")
    (playlist / "Bad.mp3").write_bytes(b"bad")
    device = tmp_path / "device"
    device.mkdir()
    original_copy = music_device._copy_device_file

    def failing_copy(
        task: Any,
        *,
        dry_run: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> music_device.DeviceFileResult:
        if task.relative_path.endswith("Bad.mp3"):
            return music_device.DeviceFileResult(
                playlist=task.playlist,
                folder=task.folder,
                relative_path=task.relative_path,
                source=str(task.source),
                destination=str(task.destination),
                action=task.action,
                size_bytes=task.size_bytes,
                ok=False,
                error="simulated copy failure",
                hint="Check device storage.",
                exit_code=1,
            )
        return original_copy(task, dry_run=dry_run, cancel_event=cancel_event)

    monkeypatch.setattr(music_device, "_copy_device_file", failing_copy)
    result = invoke(
        ["music", "sync-device", "--device", str(device), "--json"],
        env=music_env.env,
    )
    assert result.exit_code == 1
    payload = parse_json(result)
    assert payload["failed"] == 1
    assert payload["copied"] == 1
    assert payload["skipped"] == 0
    assert payload["bytes_copied"] == len(b"good")
    failures = [item for item in payload["results"] if not item["ok"]]
    assert len(failures) == 1
    assert failures[0]["relative_path"] == "Mix/Bad.mp3"
    assert failures[0]["error"] == "simulated copy failure"
    assert failures[0]["hint"] == "Check device storage."
    assert "1 of 2 device file operation(s) failed" in result.stderr
    assert (device / "Heybe" / "Mix" / "Good.mp3").exists()
    assert not (device / "Heybe" / "Mix" / "Bad.mp3").exists()
    assert [
        path
        for path in (device / "Heybe").rglob(".heybe-*")
        if path.name != music_device.DEVICE_CACHE_FILENAME
    ] == []


def test_device_sync_refuses_delete_on_empty_or_incomplete_library(
    tmp_path: Path, monkeypatch: Any
) -> None:
    empty_library = tmp_path / "empty-library"
    empty_library.mkdir()
    device = tmp_path / "device"
    device.mkdir()
    target = device.resolve() / "Heybe"
    old_file = target / "Mix" / "Old.mp3"
    old_file.parent.mkdir(parents=True)
    old_file.write_bytes(b"old")

    with pytest.raises(UsageError) as empty_error:
        music_device.sync_device(
            library=empty_library,
            device_path=device,
            delete=True,
        )
    assert "Refusing to prune" in empty_error.value.message
    assert old_file.exists()
    with pytest.raises(UsageError):
        music_device.sync_device(
            library=empty_library,
            device_path=device,
            delete=True,
            dry_run=True,
        )
    assert old_file.exists()

    library = tmp_path / "linked-library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (mix / "song.mp3").write_bytes(b"song")
    external = tmp_path / "external-playlist"
    external.mkdir()
    (external / "External.spotdl").write_text("{}", encoding="utf-8")
    (external / "external.mp3").write_bytes(b"external")
    (library / "Linked").symlink_to(external, target_is_directory=True)

    device2 = tmp_path / "device2"
    device2.mkdir()
    target2 = device2.resolve() / "Heybe"
    linked_target = target2 / "Linked" / "Old.mp3"
    linked_target.parent.mkdir(parents=True)
    linked_target.write_bytes(b"old")

    with pytest.raises(UsageError) as linked_error:
        music_device.sync_device(
            library=library,
            device_path=device2,
            delete=True,
        )
    assert "Could not completely scan" in linked_error.value.message
    assert linked_target.exists()

    report = music_device.sync_device(
        library=library,
        device_path=device2,
        delete=False,
    )
    assert report.exit_code == 1
    assert report.failed == 1
    assert report.copied == 1
    assert (target2 / "Mix" / "song.mp3").read_bytes() == b"song"
    scan_failures = [result for result in report.results if result.action == "scan"]
    assert len(scan_failures) == 1
    assert "Skipped symlinked directory" in (scan_failures[0].error or "")

    library3 = tmp_path / "walk-error-library"
    good = library3 / "Good"
    good.mkdir(parents=True)
    (good / "Good.spotdl").write_text("{}", encoding="utf-8")
    (good / "good.mp3").write_bytes(b"good")
    device3 = tmp_path / "device3"
    device3.mkdir()
    target3 = device3.resolve() / "Heybe"
    stale = target3 / "Old" / "Gone.mp3"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"stale")
    real_walk = os.walk

    def fake_walk(
        path: str | os.PathLike[str],
        *,
        topdown: bool = True,
        onerror: Any = None,
        followlinks: bool = False,
    ) -> Any:
        if onerror is not None:
            onerror(PermissionError(13, "Permission denied", str(Path(path) / "Locked")))
        yield from real_walk(
            path,
            topdown=topdown,
            onerror=onerror,
            followlinks=followlinks,
        )

    with monkeypatch.context() as patch:
        patch.setattr(music_device.os, "walk", fake_walk)
        with pytest.raises(UsageError) as incomplete_error:
            music_device.sync_device(
                library=library3,
                device_path=device3,
                delete=True,
            )
        assert "Could not completely scan" in incomplete_error.value.message
        assert stale.exists()
        error_report = music_device.sync_device(
            library=library3,
            device_path=device3,
            delete=False,
        )
    assert error_report.exit_code == 1
    assert error_report.failed == 1
    assert "Could not scan Locked" in (error_report.results[0].error or "")
    assert (target3 / "Good" / "good.mp3").read_bytes() == b"good"


def test_device_sync_rejects_root_spotdl_files(tmp_path: Path) -> None:
    library = tmp_path / "library"
    library.mkdir()
    (library / "Root.spotdl").write_text("{}", encoding="utf-8")
    (library / "Song.mp3").write_bytes(b"song")
    device = tmp_path / "device"
    device.mkdir()

    with pytest.raises(UsageError) as exc_info:
        music_device.sync_device(library=library, device_path=device)
    assert "Root-level .spotdl files are not supported" in exc_info.value.message
    assert not (device / "Heybe").exists()


def test_device_sync_rejects_symlinked_targets_and_components(tmp_path: Path) -> None:
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (mix / "Song.mp3").write_bytes(b"source")

    device = tmp_path / "device"
    device.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_song = outside / "Song.mp3"
    outside_song.write_bytes(b"outside")
    (device / "Heybe").symlink_to(outside, target_is_directory=True)
    with pytest.raises(UsageError) as root_error:
        music_device.sync_device(library=library, device_path=device)
    assert "must not be a symbolic link" in root_error.value.message
    assert outside_song.read_bytes() == b"outside"

    device2 = tmp_path / "device2"
    device2.mkdir()
    target2 = device2 / "Heybe"
    target2.mkdir()
    outside_dir = tmp_path / "outside-dir"
    outside_dir.mkdir()
    external_song = outside_dir / "Song.mp3"
    external_song.write_bytes(b"outside")
    (target2 / "Mix").symlink_to(outside_dir, target_is_directory=True)
    report = music_device.sync_device(library=library, device_path=device2)
    assert report.exit_code == 1
    assert report.failed == 1
    assert report.copied == 0
    assert "symbolic link" in (report.results[0].error or "")
    assert report.results[0].hint == music_device._SYMLINK_HINT
    assert external_song.read_bytes() == b"outside"
    assert [
        path
        for path in outside_dir.rglob(".heybe-*")
        if path.name != music_device.DEVICE_CACHE_FILENAME
    ] == []

    device3 = tmp_path / "device3"
    device3.mkdir()
    target3 = device3 / "Heybe"
    (target3 / "Mix").mkdir(parents=True)
    external_file = tmp_path / "outside.mp3"
    external_file.write_bytes(b"outside")
    (target3 / "Mix" / "Song.mp3").symlink_to(external_file)
    report2 = music_device.sync_device(library=library, device_path=device3)
    assert report2.exit_code == 1
    assert report2.failed == 1
    assert "symbolic link" in (report2.results[0].error or "")
    assert external_file.read_bytes() == b"outside"

    empty_library = tmp_path / "empty-library"
    empty = empty_library / "Empty"
    empty.mkdir(parents=True)
    (empty / "Empty.spotdl").write_text("{}", encoding="utf-8")
    device4 = tmp_path / "device4"
    device4.mkdir()
    outside_empty = tmp_path / "outside-empty"
    outside_empty.mkdir()
    target4 = device4 / "Heybe"
    target4.mkdir()
    (target4 / "Empty").symlink_to(outside_empty, target_is_directory=True)
    report3 = music_device.sync_device(library=empty_library, device_path=device4)
    assert report3.exit_code == 1
    assert report3.failed == 1
    assert report3.folders_created == 0
    assert report3.results[0].action == "mkdir"
    assert "symbolic link" in (report3.results[0].error or "")
    assert not any(outside_empty.iterdir())


def test_device_sync_detects_case_and_unicode_collisions(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(
        music_device,
        "_detect_name_folding",
        lambda _root: music_device._NameFolding(casefold=True, unicode=True),
    )
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    fake_files = [
        mix / "Song.mp3",
        mix / "song.mp3",
        mix / "Café.mp3",
        mix / "Cafe\u0301.mp3",
    ]
    original_source = music_device._source_audio_files
    monkeypatch.setattr(
        music_device,
        "_source_audio_files",
        lambda folder: fake_files if folder == mix else original_source(folder),
    )
    device = tmp_path / "device"
    device.mkdir()

    report = music_device.sync_device(library=library, device_path=device)
    assert report.exit_code == 1
    assert report.failed == 4
    assert report.copied == 0
    assert report.updated == 0
    assert all("Destination name collision" in (result.error or "") for result in report.results)
    assert all(not result.ok for result in report.results)
    assert not (device / "Heybe").exists()

    library2 = tmp_path / "library2"
    mix2 = library2 / "Mix"
    mix2.mkdir(parents=True)
    (mix2 / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (mix2 / "Artist.mp3").write_bytes(b"new-content")
    device2 = tmp_path / "device2"
    device2.mkdir()
    target2 = device2 / "Heybe"
    alias = target2 / "Mix" / "artist.mp3"
    alias.parent.mkdir(parents=True)
    alias.write_bytes(b"old")
    report2 = music_device.sync_device(
        library=library2,
        device_path=device2,
        delete=True,
    )
    assert report2.exit_code == 0
    assert report2.deleted == 0
    assert report2.copied + report2.updated == 1
    assert alias.exists()


def test_device_sync_same_size_mtime_tolerance_checks_content(tmp_path: Path) -> None:
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    source = mix / "Song.mp3"
    source.write_bytes(b"AAAA")
    device = tmp_path / "device"
    device.mkdir()
    target_file = device.resolve() / "Heybe" / "Mix" / "Song.mp3"

    initial = music_device.sync_device(library=library, device_path=device)
    assert initial.copied == 1
    assert target_file.read_bytes() == b"AAAA"

    source.write_bytes(b"BBBB")
    original_mtime = target_file.stat().st_mtime_ns
    source_atime = source.stat().st_atime_ns
    os.utime(source, ns=(source_atime, original_mtime + 1_000_000_000))
    changed = music_device.sync_device(library=library, device_path=device)
    assert changed.updated == 1
    assert changed.copied == 0
    assert changed.skipped == 0
    assert target_file.read_bytes() == b"BBBB"

    updated_mtime = target_file.stat().st_mtime_ns
    os.utime(source, ns=(source_atime, updated_mtime + 1_000_000_000))
    same = music_device.sync_device(library=library, device_path=device)
    assert same.skipped == 1
    assert same.updated == 0
    assert same.copied == 0
    assert same.bytes_copied == 0
    assert target_file.read_bytes() == b"BBBB"


def test_device_sync_cancellation_stops_copies_and_cleans_temp_files(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    for name in ("a.mp3", "b.mp3"):
        (mix / name).write_bytes(b"content")
    device = tmp_path / "device"
    device.mkdir()
    target = device / "Heybe"

    event = threading.Event()
    event.set()
    with pytest.raises(ProcessCancelledError):
        music_device.sync_device(
            library=library,
            device_path=device,
            cancel_event=event,
        )
    assert not target.exists()

    event2 = threading.Event()
    original_copy2 = music_device.shutil.copy2

    def cancelling_copy(source: Any, destination: Any, *args: Any, **kwargs: Any) -> Any:
        result = original_copy2(source, destination, *args, **kwargs)
        event2.set()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(music_device.shutil, "copy2", cancelling_copy)
        with pytest.raises(ProcessCancelledError):
            music_device.sync_device(
                library=library,
                device_path=device,
                cancel_event=event2,
            )
    assert not list(target.rglob("*.mp3"))
    assert [
        path for path in target.rglob(".heybe-*") if path.name != music_device.DEVICE_CACHE_FILENAME
    ] == []


def test_device_sync_enumeration_failure_preserves_that_target_folder(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    locked = library / "Locked"
    locked.mkdir(parents=True)
    (locked / "Locked.spotdl").write_text("{}", encoding="utf-8")
    good = library / "Good"
    good.mkdir(parents=True)
    (good / "Good.spotdl").write_text("{}", encoding="utf-8")
    (good / "Good.mp3").write_bytes(b"good")

    device = tmp_path / "device"
    device.mkdir()
    target = device.resolve() / "Heybe"
    locked_old = target / "Locked" / "Old.mp3"
    locked_old.parent.mkdir(parents=True)
    locked_old.write_bytes(b"old")
    other_old = target / "Other" / "Old.mp3"
    other_old.parent.mkdir(parents=True)
    other_old.write_bytes(b"old")

    original_source = music_device._source_audio_files

    def failing_source(folder: Path) -> list[Path]:
        if folder.name == "Locked":
            raise PermissionError(13, "Permission denied", str(folder))
        return original_source(folder)

    monkeypatch.setattr(music_device, "_source_audio_files", failing_source)
    report = music_device.sync_device(
        library=library,
        device_path=device,
        delete=True,
    )
    assert report.exit_code == 1
    assert report.failed == 1
    assert report.copied == 1
    assert report.deleted == 1
    assert locked_old.exists()
    assert (target / "Good" / "Good.mp3").read_bytes() == b"good"
    assert not other_old.exists()
    scan = [result for result in report.results if result.action == "scan"]
    assert len(scan) == 1
    assert "Locked" in (scan[0].error or "")


def test_device_sync_empty_playlist_folder_preview_and_callbacks(
    tmp_path: Path,
) -> None:
    library = tmp_path / "library"
    empty = library / "Empty"
    empty.mkdir(parents=True)
    (empty / "Empty.spotdl").write_text("{}", encoding="utf-8")
    device = tmp_path / "device"
    device.mkdir()
    target = device.resolve() / "Heybe"

    dry_totals: list[int] = []
    dry_completed: list[str] = []
    dry = music_device.sync_device(
        library=library,
        device_path=device,
        dry_run=True,
        on_total=dry_totals.append,
        on_complete=lambda result: dry_completed.append(result.action),
    )
    assert dry.folders_created == 1
    assert len(dry.results) == 1
    assert dry.results[0].action == "mkdir"
    assert dry.results[0].relative_path == "Empty"
    assert dry_totals == [1]
    assert dry_completed == ["mkdir"]
    assert not target.exists()

    totals: list[int] = []
    completed: list[str] = []
    actual = music_device.sync_device(
        library=library,
        device_path=device,
        on_total=totals.append,
        on_complete=lambda result: completed.append(result.action),
    )
    assert actual.folders_created == 1
    assert actual.results[0].action == "mkdir"
    assert actual.results[0].ok is True
    assert totals == [1]
    assert completed == ["mkdir"]
    assert (target / "Empty").is_dir()

    again_totals: list[int] = []
    again = music_device.sync_device(
        library=library,
        device_path=device,
        on_total=again_totals.append,
    )
    assert again.folders_created == 0
    assert again.results == ()
    assert again_totals == [0]


def test_device_sync_mkdir_delete_and_stat_failure_reporting(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    empty = library / "Empty"
    empty.mkdir(parents=True)
    (empty / "Empty.spotdl").write_text("{}", encoding="utf-8")
    device = tmp_path / "device"
    device.mkdir()
    target = device.resolve() / "Heybe"
    blocker = target / "Empty"
    blocker.parent.mkdir(parents=True)
    blocker.write_text("not a directory", encoding="utf-8")

    blocked = music_device.sync_device(library=library, device_path=device)
    assert blocked.failed == 1
    assert blocked.folders_created == 0
    assert blocked.results[0].action == "mkdir"
    assert blocked.results[0].hint == music_device._PATH_BLOCKER_HINT
    assert "not a directory" in (blocked.results[0].error or "")
    assert blocker.read_text(encoding="utf-8") == "not a directory"

    library2 = tmp_path / "library2"
    empty2 = library2 / "Empty2"
    empty2.mkdir(parents=True)
    (empty2 / "Empty2.spotdl").write_text("{}", encoding="utf-8")
    device2 = tmp_path / "device2"
    device2.mkdir()
    original_mkdir = music_device.Path.mkdir

    def failing_mkdir(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.name == "Empty2":
            raise PermissionError(13, "Permission denied", str(self))
        original_mkdir(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(music_device.Path, "mkdir", failing_mkdir)
        mkdir_failed = music_device.sync_device(library=library2, device_path=device2)
    assert mkdir_failed.failed == 1
    assert mkdir_failed.folders_created == 0
    assert "Permission denied" in (mkdir_failed.results[0].error or "")
    assert mkdir_failed.results[0].action == "mkdir"

    bad_dir = tmp_path / "Some" / "Folder.mp3"
    bad_dir.mkdir(parents=True)
    delete_failed = music_device._delete_device_file(
        bad_dir,
        "Mix/Folder.mp3",
        size_bytes=0,
        dry_run=False,
    )
    assert delete_failed.ok is False
    assert "Could not delete" in (delete_failed.error or "")
    assert delete_failed.folder == "Mix"
    assert delete_failed.playlist == "Mix"
    assert bad_dir.exists()
    root_delete = music_device._delete_device_file(
        tmp_path / "Old.mp3",
        "Old.mp3",
        size_bytes=0,
        dry_run=True,
    )
    assert root_delete.folder == "."
    assert root_delete.playlist == ""

    library3 = tmp_path / "library3"
    mix3 = library3 / "Mix"
    mix3.mkdir(parents=True)
    (mix3 / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (mix3 / "Bad.mp3").write_bytes(b"bad")
    (mix3 / "Good.mp3").write_bytes(b"good")
    device3 = tmp_path / "device3"
    device3.mkdir()
    original_stat = music_device.Path.stat

    def failing_stat(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.parent == mix3 and self.name == "Bad.mp3":
            raise PermissionError(13, "Permission denied", str(self))
        return original_stat(self, *args, **kwargs)

    def source_files(folder: Path) -> list[Path]:
        return [folder / "Bad.mp3", folder / "Good.mp3"]

    with monkeypatch.context() as patch:
        patch.setattr(music_device, "_source_audio_files", source_files)
        patch.setattr(music_device.Path, "stat", failing_stat)
        stat_failed = music_device.sync_device(library=library3, device_path=device3)
    assert stat_failed.failed == 1
    assert stat_failed.copied == 1
    failures = [result for result in stat_failed.results if not result.ok]
    assert len(failures) == 1
    assert "Could not read Mix/Bad.mp3" in (failures[0].error or "")
    assert (device3 / "Heybe" / "Mix" / "Good.mp3").read_bytes() == b"good"
    assert not (device3 / "Heybe" / "Mix" / "Bad.mp3").exists()


def test_device_name_folding_preserves_raw_paths_when_disabled() -> None:
    raw = music_device._NameFolding(casefold=False, unicode=False)
    folded = music_device._NameFolding(casefold=True, unicode=True)
    assert music_device._path_key("Mix/Song.mp3", raw) != music_device._path_key(
        "mix/song.mp3", raw
    )
    assert music_device._path_key("Mix/Café.mp3", raw) != music_device._path_key(
        "Mix/Cafe\u0301.mp3", raw
    )
    assert music_device._path_key("Mix/Song.mp3", folded) == music_device._path_key(
        "mix/song.mp3", folded
    )
    assert music_device._path_key("Mix/Café.mp3", folded) == music_device._path_key(
        "Mix/Cafe\u0301.mp3", folded
    )


def test_device_sync_case_sensitive_target_keeps_case_distinct_files(tmp_path: Path) -> None:
    if music_device._detect_casefold_names(tmp_path):
        pytest.skip("requires a case-sensitive filesystem")
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (mix / "Song.mp3").write_bytes(b"upper")
    (mix / "song.mp3").write_bytes(b"lower")
    device = tmp_path / "device"
    device.mkdir()

    report = music_device.sync_device(library=library, device_path=device)
    target = device.resolve() / "Heybe" / "Mix"
    assert report.exit_code == 0
    assert report.copied == 2
    assert report.failed == 0
    assert (target / "Song.mp3").read_bytes() == b"upper"
    assert (target / "song.mp3").read_bytes() == b"lower"


def test_device_sync_case_sensitive_target_deletes_old_case_after_rename(
    tmp_path: Path,
) -> None:
    if music_device._detect_casefold_names(tmp_path):
        pytest.skip("requires a case-sensitive filesystem")
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (mix / "Artist.mp3").write_bytes(b"new")
    device = tmp_path / "device"
    device.mkdir()
    target = device.resolve() / "Heybe"
    old = target / "Mix" / "artist.mp3"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")

    report = music_device.sync_device(library=library, device_path=device, delete=True)
    assert report.exit_code == 0
    assert report.copied == 1
    assert report.deleted == 1
    assert not old.exists()
    assert (target / "Mix" / "Artist.mp3").read_bytes() == b"new"


def test_device_sync_reports_folder_alias_collisions_on_casefolded_target(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    library.mkdir()
    device = tmp_path / "device"
    device.mkdir()
    target = device.resolve() / "Heybe"
    old = target / "Mix" / "Old.mp3"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    monkeypatch.setattr(
        music_device,
        "_detect_name_folding",
        lambda _root: music_device._NameFolding(casefold=True, unicode=True),
    )

    def discovery(_library: Path) -> music_device._Discovery:
        return music_device._Discovery(
            playlists=((library / "Mix", "Mix"), (library / "mix", "mix")),
            issues=(),
        )

    monkeypatch.setattr(music_device, "_discover_playlists", discovery)
    report = music_device.sync_device(library=library, device_path=device, delete=True)
    assert report.exit_code == 1
    assert report.failed == 2
    assert report.copied == 0
    assert all(result.action == "scan" for result in report.results)
    assert all("Destination folder collision" in (result.error or "") for result in report.results)
    assert old.exists()


def test_device_sync_discovery_metadata_permission_errors_are_reported(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    good = library / "Good"
    good.mkdir(parents=True)
    (good / "Good.spotdl").write_text("{}", encoding="utf-8")
    (good / "Good.mp3").write_bytes(b"good")
    device = tmp_path / "device"
    device.mkdir()
    stale = device.resolve() / "Heybe" / "Old" / "Gone.mp3"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"stale")
    original_is_symlink = music_device.Path.is_symlink

    def failing_spotdl(self: Path) -> bool:
        if self.name == "Good.spotdl":
            raise PermissionError(13, "Permission denied", str(self))
        return original_is_symlink(self)

    with monkeypatch.context() as patch:
        patch.setattr(music_device.Path, "is_symlink", failing_spotdl)
        with pytest.raises(UsageError) as incomplete:
            music_device.sync_device(library=library, device_path=device, delete=True)
        report = music_device.sync_device(library=library, device_path=device)
    assert "Could not completely scan" in incomplete.value.message
    assert stale.exists()
    assert report.exit_code == 1
    assert report.failed == 1
    scan = [result for result in report.results if result.action == "scan"]
    assert len(scan) == 1
    assert "Could not inspect Good/Good.spotdl" in (scan[0].error or "")
    assert "Permission denied" in (scan[0].error or "")

    library2 = tmp_path / "library2"
    locked = library2 / "Locked"
    locked.mkdir(parents=True)
    (locked / "Locked.spotdl").write_text("{}", encoding="utf-8")
    device2 = tmp_path / "device2"
    device2.mkdir()
    stale2 = device2.resolve() / "Heybe" / "Old" / "Gone.mp3"
    stale2.parent.mkdir(parents=True)
    stale2.write_bytes(b"stale")

    def failing_dir(self: Path) -> bool:
        if self == locked:
            raise PermissionError(13, "Permission denied", str(self))
        return original_is_symlink(self)

    with monkeypatch.context() as patch:
        patch.setattr(music_device.Path, "is_symlink", failing_dir)
        with pytest.raises(UsageError):
            music_device.sync_device(library=library2, device_path=device2, delete=True)
        dir_report = music_device.sync_device(library=library2, device_path=device2)
    assert stale2.exists()
    assert dir_report.exit_code == 1
    assert dir_report.failed == 1
    assert "Could not inspect directory Locked" in (dir_report.results[0].error or "")


def test_device_sync_target_metadata_permission_errors_are_reported(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    (mix / "Song.mp3").write_bytes(b"song")
    device = tmp_path / "device"
    device.mkdir()
    blocked = device.resolve() / "Heybe" / "Mix"
    blocked.mkdir(parents=True)
    original_is_symlink = music_device.Path.is_symlink

    def failing_target(self: Path) -> bool:
        if self == blocked:
            raise PermissionError(13, "Permission denied", str(self))
        return original_is_symlink(self)

    with monkeypatch.context() as patch:
        patch.setattr(music_device.Path, "is_symlink", failing_target)
        report = music_device.sync_device(library=library, device_path=device)
    assert report.exit_code == 1
    assert report.failed == 1
    assert report.copied == 0
    result = report.results[0]
    assert result.action == "copy"
    assert "could not inspect managed path Mix" in (result.error or "")
    assert "Permission denied" in (result.error or "")
    assert result.hint == music_device._PATH_INSPECT_HINT
    assert not (blocked / "Song.mp3").exists()


def test_device_sync_same_size_change_detected_with_preserved_mtime(
    tmp_path: Path,
) -> None:
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    source = mix / "Song.mp3"
    source.write_bytes(b"AAAA")
    original = source.stat()
    device = tmp_path / "device"
    device.mkdir()
    target_file = device.resolve() / "Heybe" / "Mix" / "Song.mp3"

    initial = music_device.sync_device(library=library, device_path=device)
    assert initial.copied == 1
    assert (device.resolve() / "Heybe" / music_device.DEVICE_CACHE_FILENAME).is_file()

    time.sleep(0.02)
    source.write_bytes(b"BBBB")
    os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert source.stat().st_mtime_ns == original.st_mtime_ns
    changed = music_device.sync_device(library=library, device_path=device)
    assert changed.exit_code == 0
    assert changed.updated == 1
    assert changed.copied == 0
    assert changed.skipped == 0
    assert target_file.read_bytes() == b"BBBB"


def test_device_sync_cache_avoids_rereading_coarse_timestamp_files(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    source = mix / "Song.mp3"
    source.write_bytes(b"coarse-content")
    source_seconds = (time.time_ns() // 1_000_000_000) * 1_000_000_000
    source_ns = source_seconds + 750_000_000
    os.utime(source, ns=(source_ns, source_ns))
    device = tmp_path / "device"
    device.mkdir()
    target_root = device.resolve() / "Heybe"
    target_file = target_root / "Mix" / "Song.mp3"
    original_copy2 = music_device.shutil.copy2

    def coarse_copy2(source_path: Any, destination: Any, *args: Any, **kwargs: Any) -> Any:
        result = original_copy2(source_path, destination, *args, **kwargs)
        dest_stat = os.stat(destination)
        rounded_mtime = (dest_stat.st_mtime_ns // 1_000_000_000) * 1_000_000_000
        os.utime(destination, ns=(dest_stat.st_atime_ns, rounded_mtime))
        return result

    with monkeypatch.context() as patch:
        patch.setattr(music_device.shutil, "copy2", coarse_copy2)
        initial = music_device.sync_device(library=library, device_path=device)
    assert initial.exit_code == 0
    assert initial.copied == 1
    assert target_file.stat().st_mtime_ns != source.stat().st_mtime_ns
    assert (target_root / music_device.DEVICE_CACHE_FILENAME).is_file()

    def unexpected_content_read(_left: Path, _right: Path) -> bool:
        raise AssertionError("cached coarse-timestamp file should not be reread")

    with monkeypatch.context() as patch:
        patch.setattr(music_device, "_same_content", unexpected_content_read)
        second = music_device.sync_device(library=library, device_path=device)
    assert second.exit_code == 0
    assert second.skipped == 1
    assert second.updated == 0
    assert second.copied == 0


def test_device_sync_cancellation_during_prune_is_observed(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    good = library / "Good"
    good.mkdir(parents=True)
    (good / "Good.spotdl").write_text("{}", encoding="utf-8")
    (good / "Good.mp3").write_bytes(b"good")
    device = tmp_path / "device"
    device.mkdir()
    empty = device.resolve() / "Heybe" / "Empty"
    empty.mkdir(parents=True)
    event = threading.Event()
    original_rmdir = music_device.Path.rmdir

    def cancelling_rmdir(self: Path, *args: Any, **kwargs: Any) -> None:
        original_rmdir(self, *args, **kwargs)
        if self == empty:
            event.set()

    with monkeypatch.context() as patch:
        patch.setattr(music_device.Path, "rmdir", cancelling_rmdir)
        with pytest.raises(ProcessCancelledError):
            music_device.sync_device(
                library=library,
                device_path=device,
                delete=True,
                cancel_event=event,
            )
    assert not empty.exists()


def test_device_sync_cancellation_during_mkdir_is_observed(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    empty = library / "Empty"
    empty.mkdir(parents=True)
    (empty / "Empty.spotdl").write_text("{}", encoding="utf-8")
    device = tmp_path / "device"
    device.mkdir()
    target_folder = device.resolve() / "Heybe" / "Empty"
    event = threading.Event()
    original_mkdir = music_device.Path.mkdir

    def cancelling_mkdir(self: Path, *args: Any, **kwargs: Any) -> None:
        original_mkdir(self, *args, **kwargs)
        if self == target_folder:
            event.set()

    with monkeypatch.context() as patch:
        patch.setattr(music_device.Path, "mkdir", cancelling_mkdir)
        with pytest.raises(ProcessCancelledError):
            music_device.sync_device(
                library=library,
                device_path=device,
                cancel_event=event,
            )
    assert target_folder.is_dir()


def test_device_sync_reports_ancestor_folder_alias_collisions_on_casefolded_target(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    library.mkdir()
    device = tmp_path / "device"
    device.mkdir()
    target = device.resolve() / "Heybe"
    old = target / "Mix" / "Legacy" / "Old.mp3"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    monkeypatch.setattr(
        music_device,
        "_detect_name_folding",
        lambda _root: music_device._NameFolding(casefold=True, unicode=True),
    )

    def discovery(_library: Path) -> music_device._Discovery:
        return music_device._Discovery(
            playlists=(
                (library / "Mix" / "Sub", "Mix/Sub"),
                (library / "mix" / "Other", "mix/Other"),
            ),
            issues=(),
        )

    monkeypatch.setattr(music_device, "_discover_playlists", discovery)
    report = music_device.sync_device(library=library, device_path=device, delete=True)
    assert report.exit_code == 1
    assert report.failed == 2
    assert report.copied == 0
    assert all(result.action == "scan" for result in report.results)
    assert all("Destination folder collision" in (result.error or "") for result in report.results)
    assert old.exists()


def test_device_sync_delete_reports_target_scan_permission_errors(
    tmp_path: Path, monkeypatch: Any
) -> None:
    library = tmp_path / "library"
    good = library / "Good"
    good.mkdir(parents=True)
    (good / "Good.spotdl").write_text("{}", encoding="utf-8")
    (good / "Good.mp3").write_bytes(b"good")
    device = tmp_path / "device"
    device.mkdir()
    target = device.resolve() / "Heybe"
    old = target / "Mix" / "Old.mp3"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    blocked_dir = target / "Mix"
    original_is_symlink = music_device.Path.is_symlink

    def failing_mix(self: Path) -> bool:
        if self == blocked_dir:
            raise PermissionError(13, "Permission denied", str(self))
        return original_is_symlink(self)

    with monkeypatch.context() as patch:
        patch.setattr(music_device.Path, "is_symlink", failing_mix)
        report = music_device.sync_device(library=library, device_path=device, delete=True)
    assert report.exit_code == 1
    assert report.failed == 1
    assert report.copied == 1
    assert old.exists()
    assert (target / "Good" / "Good.mp3").read_bytes() == b"good"
    scan = [result for result in report.results if result.action == "scan"]
    assert len(scan) == 1
    assert "Could not inspect Mix" in (scan[0].error or "")
    assert scan[0].hint == music_device._PATH_INSPECT_HINT


def test_device_load_cache_rejects_oversized_cache(tmp_path: Path, monkeypatch: Any) -> None:
    target = tmp_path / "Heybe"
    target.mkdir()
    cache = target / music_device.DEVICE_CACHE_FILENAME
    cache.write_text('{"version": 1, "entries": {}}', encoding="utf-8")
    monkeypatch.setattr(music_device, "_CACHE_MAX_BYTES", 4)
    assert music_device._load_cache(target) == {}
