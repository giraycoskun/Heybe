"""Tests for spotDL playlist folders and music library synchronization."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from heybe.core.errors import NotFoundError, UsageError
from heybe.core.process import ProcessRunner
from heybe.integrations.spotdl import SpotDLAdapter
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
