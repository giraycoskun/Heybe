"""Tests for configuration paths, precedence, env overrides, and commands."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from heybe.core.config import (
    DEFAULT_CONFIG_TOML,
    HeybeConfig,
    config_to_dict,
    config_to_toml,
    init_text_file,
    load_config,
)
from heybe.core.errors import ConfigurationError
from heybe.core.paths import AppPaths
from tests.helpers import parse_json


def test_xdg_paths_resolution(tmp_path):
    env = {
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
    }
    paths = AppPaths.from_env(env)
    assert paths.config_file == tmp_path / "cfg" / "heybe" / "config.toml"
    assert paths.jobs_file == tmp_path / "cfg" / "heybe" / "jobs.toml"
    assert paths.scripts_file == tmp_path / "cfg" / "heybe" / "scripts.toml"
    assert paths.history_db == tmp_path / "data" / "heybe" / "history.db"
    assert paths.logs_dir == tmp_path / "state" / "heybe" / "logs"
    assert paths.locks_dir == tmp_path / "state" / "heybe" / "locks"
    assert paths.cache_dir == tmp_path / "cache" / "heybe"
    assert paths.systemd_dir == tmp_path / "cfg" / "systemd" / "user"
    assert paths.launchd_dir == tmp_path / "home" / "Library" / "LaunchAgents"

    overridden = AppPaths.from_env(
        {
            **env,
            "HEYBE_CONFIG": str(tmp_path / "special.toml"),
            "HEYBE_JOBS_FILE": str(tmp_path / "jobs.toml"),
            "HEYBE_SCRIPTS_FILE": str(tmp_path / "scripts.toml"),
            "HEYBE_HISTORY_DB": str(tmp_path / "history.db"),
            "HEYBE_LOGS_DIR": str(tmp_path / "logs"),
            "HEYBE_SYSTEMD_USER_DIR": str(tmp_path / "systemd"),
            "HEYBE_LAUNCHD_AGENTS_DIR": str(tmp_path / "agents"),
        },
        config_override=tmp_path / "cli.toml",
    )
    assert overridden.config_file == tmp_path / "cli.toml"
    assert overridden.jobs_file == tmp_path / "jobs.toml"
    assert overridden.scripts_file == tmp_path / "scripts.toml"
    assert overridden.history_db == tmp_path / "history.db"
    assert overridden.logs_dir == tmp_path / "logs"
    assert overridden.systemd_dir == tmp_path / "systemd"
    assert overridden.launchd_dir == tmp_path / "agents"


def test_xdg_defaults_when_unset(tmp_path):
    env = {"HOME": str(tmp_path / "home")}
    paths = AppPaths.from_env(env)
    home = tmp_path / "home"
    assert paths.config_file == home / ".config" / "heybe" / "config.toml"
    assert paths.history_db == home / ".local" / "share" / "heybe" / "history.db"
    assert paths.logs_dir == home / ".local" / "state" / "heybe" / "logs"
    assert paths.cache_dir == home / ".cache" / "heybe"


def test_missing_config_returns_defaults(tmp_path):
    config = load_config(tmp_path / "missing.toml", env={})
    assert config == HeybeConfig()
    assert config.media.concurrency == 2
    assert config.files.concurrency == 2
    assert config.music.library == "~/Music"
    assert config.music.cookie_file is None
    assert config.music.concurrency == 2
    assert config.music.device_path is None
    assert config.music.device_folder == "Heybe"
    assert config.notify.discord_timeout == 10.0
    assert config.notify.ntfy_server == "https://ntfy.sh"
    assert config.notify.ntfy_topic is None
    assert config.notify.ntfy_timeout == 10.0


def test_toml_and_env_overrides(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        "[media]\nconcurrency = 3\n"
        "[files]\nconcurrency = 3\n"
        "[music]\nlibrary = '/from/toml/library'\ncookie_file = '/from/toml/cookies.txt'\nconcurrency = 3\n"
        "device_path = '/device/from/toml'\ndevice_folder = 'Music'\n"
        "[notify]\ndiscord_timeout = 5.0\nntfy_server = 'https://ntfy.example.com'\n"
        "ntfy_topic = 'toml-topic'\nntfy_timeout = 4.0\n"
        "[tools]\nffmpeg = '/from/toml'\n",
        encoding="utf-8",
    )
    config = load_config(path, env={})
    assert config.media.concurrency == 3
    assert config.files.concurrency == 3
    assert config.music.library == "/from/toml/library"
    assert config.music.cookie_file == "/from/toml/cookies.txt"
    assert config.music.concurrency == 3
    assert config.music.device_path == "/device/from/toml"
    assert config.music.device_folder == "Music"
    assert config.notify.discord_timeout == 5.0
    assert config.notify.ntfy_server == "https://ntfy.example.com"
    assert config.notify.ntfy_topic == "toml-topic"
    assert config.notify.ntfy_timeout == 4.0
    assert config.tools.ffmpeg == "/from/toml"

    config = load_config(
        path,
        env={
            "HEYBE_MEDIA_CONCURRENCY": "4",
            "HEYBE_FILES_CONCURRENCY": "4",
            "HEYBE_MUSIC_LIBRARY": "/from/env/library",
            "HEYBE_MUSIC_COOKIE_FILE": "/from/env/cookies.txt",
            "HEYBE_MUSIC_CONCURRENCY": "4",
            "HEYBE_MUSIC_DEVICE_PATH": "/device/from/env",
            "HEYBE_MUSIC_DEVICE_FOLDER": "EnvMusic",
            "HEYBE_NOTIFY_DISCORD_TIMEOUT": "2.5",
            "HEYBE_NOTIFY_NTFY_SERVER": "https://ntfy.env.example",
            "HEYBE_NOTIFY_NTFY_TOPIC": "env-topic",
            "HEYBE_NOTIFY_NTFY_TIMEOUT": "3.5",
            "HEYBE_TOOLS_FFMPEG": "/from/env",
            "HEYBE_JOBS_HISTORY_MAX_ENTRIES": "7",
        },
    )
    assert config.media.concurrency == 4
    assert config.files.concurrency == 4
    assert config.music.library == "/from/env/library"
    assert config.music.cookie_file == "/from/env/cookies.txt"
    assert config.music.concurrency == 4
    assert config.music.device_path == "/device/from/env"
    assert config.music.device_folder == "EnvMusic"
    assert config.notify.discord_timeout == 2.5
    assert config.notify.ntfy_server == "https://ntfy.env.example"
    assert config.notify.ntfy_topic == "env-topic"
    assert config.notify.ntfy_timeout == 3.5
    assert config.tools.ffmpeg == "/from/env"
    assert config.jobs.history_max_entries == 7


def test_invalid_config_reports_errors(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[media]\nconcurrency = 999\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={})
    assert "media.concurrency" in exc_info.value.message

    path.write_text("[files]\nconcurrency = 0\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={})
    assert "files.concurrency" in exc_info.value.message

    path.write_text("[music]\nconcurrency = 0\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={})
    assert "music.concurrency" in exc_info.value.message

    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={"HEYBE_MEDIA_CONCURRENCY": "abc"})
    assert "HEYBE_MEDIA_CONCURRENCY" in exc_info.value.message
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={"HEYBE_FILES_CONCURRENCY": "abc"})
    assert "HEYBE_FILES_CONCURRENCY" in exc_info.value.message
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={"HEYBE_MUSIC_CONCURRENCY": "abc"})
    assert "HEYBE_MUSIC_CONCURRENCY" in exc_info.value.message
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={"HEYBE_MUSIC_DEVICE_FOLDER": "bad/name"})
    assert "music.device_folder" in exc_info.value.message
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={"HEYBE_MUSIC_DEVICE_FOLDER": "x" * 121})
    assert "music.device_folder" in exc_info.value.message

    path.write_text("[notify]\nntfy_server = 'ftp://ntfy.example.com'\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={})
    assert "notify.ntfy_server" in exc_info.value.message

    path.write_text("[notify]\nntfy_topic = 'bad topic'\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={})
    assert "notify.ntfy_topic" in exc_info.value.message

    path.write_text("[notify]\nntfy_timeout = 0\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={})
    assert "notify.ntfy_timeout" in exc_info.value.message

    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={"HEYBE_NOTIFY_NTFY_TIMEOUT": "abc"})
    assert "HEYBE_NOTIFY_NTFY_TIMEOUT" in exc_info.value.message

    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text("[media\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(bad_toml, env={})
    assert "Invalid TOML" in exc_info.value.message

    empty_library = tmp_path / "empty-library.toml"
    empty_library.write_text("[music]\nlibrary = '   '\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(empty_library, env={})
    assert "music.library" in exc_info.value.message

    empty_tool = tmp_path / "empty-tool.toml"
    empty_tool.write_text("[tools]\nffmpeg = '   '\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(empty_tool, env={})
    assert "tools.ffmpeg" in exc_info.value.message


def test_unknown_config_key_is_rejected(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[unknown]\nvalue = 1\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_config(path, env={})
    assert "unknown" in exc_info.value.message


def test_config_to_toml_roundtrip():
    config = HeybeConfig()
    text = config_to_toml(config)
    parsed = tomllib.loads(text)
    assert parsed["media"]["concurrency"] == 2
    assert parsed["files"]["concurrency"] == 2
    assert parsed["music"]["library"] == "~/Music"
    assert parsed["music"]["concurrency"] == 2
    assert parsed["music"]["device_folder"] == "Heybe"
    assert parsed["notify"]["ntfy_server"] == "https://ntfy.sh"
    assert parsed["notify"]["ntfy_timeout"] == 10.0
    assert parsed["jobs"]["log_max_bytes"] == 1_048_576
    assert config_to_dict(config)["notify"]["discord_timeout"] == 10.0


def test_config_show_redacts_music_cookie_file(invoke, tmp_path):
    config = tmp_path / "config.toml"
    config.write_text(
        "[music]\nlibrary = '/music'\ncookie_file = '/private/cookies.txt'\n"
        "[notify]\nntfy_topic = 'private-topic'\n",
        encoding="utf-8",
    )
    result = invoke(["config", "show", "--json", "--config", str(config)])
    assert result.exit_code == 0
    assert "/private/cookies.txt" not in result.stdout
    assert "private-topic" not in result.stdout
    payload = parse_json(result)
    assert payload["music"]["cookie_file"] == "***"
    assert payload["notify"]["ntfy_topic"] == "***"


def test_init_text_file_refuses_overwrite(tmp_path):
    path = tmp_path / "file.txt"
    init_text_file(path, "one")
    with pytest.raises(ConfigurationError):
        init_text_file(path, "two")
    init_text_file(path, "two", force=True)
    assert path.read_text() == "two"


def test_config_commands_lifecycle(invoke, xdg_env, tmp_path, app_paths):
    result = invoke(["config", "init"])
    assert result.exit_code == 0
    assert app_paths.config_file.exists()
    assert app_paths.config_file.read_text(encoding="utf-8") == DEFAULT_CONFIG_TOML
    assert "Available configuration:" in result.stdout
    assert "[music]" in result.stdout
    assert 'library = "~/Music"' in result.stdout
    assert "history_max_entries = 1000" in result.stdout

    second = invoke(["config", "init"])
    assert second.exit_code == 2
    assert "already exists" in second.stderr

    forced = invoke(["config", "init", "--force", "--all"])
    assert forced.exit_code == 0
    assert app_paths.jobs_file.exists()
    assert app_paths.scripts_file.exists()

    show_json = invoke(["config", "show", "--json"])
    assert show_json.exit_code == 0
    payload = parse_json(show_json)
    assert payload["media"]["concurrency"] == 2
    assert payload["files"]["concurrency"] == 2
    assert payload["music"]["concurrency"] == 2
    assert payload["music"]["device_folder"] == "Heybe"
    assert payload["notify"]["ntfy_server"] == "https://ntfy.sh"

    show_toml = invoke(["config", "show"])
    assert show_toml.exit_code == 0
    assert tomllib.loads(show_toml.stdout)["scripts"]["default_timeout"] == 300

    validate = invoke(["config", "validate"])
    assert validate.exit_code == 0
    assert "valid" in validate.stdout.lower()

    validate_json = invoke(["config", "validate", "--json"])
    assert parse_json(validate_json)["valid"] is True

    path_result = invoke(["config", "path"])
    assert path_result.stdout.strip() == str(app_paths.config_file)

    all_paths = invoke(["config", "path", "--all", "--json"])
    all_payload = parse_json(all_paths)
    assert all_payload["config_file"] == str(app_paths.config_file)
    assert all_payload["history_db"] == str(app_paths.history_db)


def test_config_init_dry_run_does_not_write(invoke, app_paths):
    result = invoke(["config", "init", "--dry-run", "--json"])
    assert result.exit_code == 0
    payload = parse_json(result)
    assert payload["dry_run"] is True
    assert str(app_paths.config_file) in payload["created"]
    assert not app_paths.config_file.exists()

    preview = invoke(["config", "init", "--dry-run"])
    assert preview.exit_code == 0
    assert f"[dry-run] Would create {app_paths.config_file}" in preview.stdout
    assert "Available configuration:" in preview.stdout
    assert "[music]" in preview.stdout
    assert not app_paths.config_file.exists()


def test_config_validate_errors(invoke, app_paths):
    missing = invoke(["config", "validate"])
    assert missing.exit_code == 2
    assert "does not exist" in missing.stderr

    app_paths.config_file.parent.mkdir(parents=True, exist_ok=True)
    app_paths.config_file.write_text("[media]\nconcurrency = 0\n", encoding="utf-8")
    invalid = invoke(["config", "validate", "--json"])
    assert invalid.exit_code == 2
    assert invalid.stdout == ""
    assert "HEYBE" not in invalid.stderr
    assert json_error_message(invalid.stderr)


def json_error_message(stderr: str) -> str:
    import json

    payload = json.loads(stderr)
    return payload["error"]["message"]


def test_media_concurrency_precedence_end_to_end(invoke, app_paths, tmp_path):
    app_paths.config_file.parent.mkdir(parents=True, exist_ok=True)
    app_paths.config_file.write_text("[media]\nconcurrency = 3\n", encoding="utf-8")
    media = tmp_path / "clip.mov"
    media.write_bytes(b"data")

    from_config = invoke(["media", "convert", str(media), "--format", "mp4", "--dry-run", "--json"])
    assert parse_json(from_config)["concurrency"] == 3

    from_env = invoke(
        ["media", "convert", str(media), "--format", "mp4", "--dry-run", "--json"],
        env={"HEYBE_MEDIA_CONCURRENCY": "4"},
    )
    assert parse_json(from_env)["concurrency"] == 4

    from_cli = invoke(
        [
            "media",
            "convert",
            str(media),
            "--format",
            "mp4",
            "--concurrency",
            "5",
            "--dry-run",
            "--json",
        ],
        env={"HEYBE_MEDIA_CONCURRENCY": "4"},
    )
    assert parse_json(from_cli)["concurrency"] == 5


def test_batch_parallel_concurrency_precedence_end_to_end(invoke, app_paths, tmp_path):
    app_paths.config_file.parent.mkdir(parents=True, exist_ok=True)
    app_paths.config_file.write_text(
        "[music]\nconcurrency = 3\n[files]\nconcurrency = 3\n",
        encoding="utf-8",
    )
    library = tmp_path / "library"
    mix = library / "Mix"
    mix.mkdir(parents=True)
    (mix / "Mix.spotdl").write_text("{}", encoding="utf-8")
    scan = tmp_path / "scan"
    scan.mkdir()

    music_config = invoke(["music", "sync-all", "--library", str(library), "--dry-run", "--json"])
    assert parse_json(music_config)["concurrency"] == 3
    music_env = invoke(
        ["music", "sync-all", "--library", str(library), "--dry-run", "--json"],
        env={"HEYBE_MUSIC_CONCURRENCY": "4"},
    )
    assert parse_json(music_env)["concurrency"] == 4
    music_cli = invoke(
        [
            "music",
            "sync-all",
            "--library",
            str(library),
            "--concurrency",
            "5",
            "--dry-run",
            "--json",
        ],
        env={"HEYBE_MUSIC_CONCURRENCY": "4"},
    )
    assert parse_json(music_cli)["concurrency"] == 5

    files_config = invoke(["files", "duplicates", str(scan), "--json"])
    assert parse_json(files_config)["concurrency"] == 3
    files_env = invoke(
        ["files", "duplicates", str(scan), "--json"],
        env={"HEYBE_FILES_CONCURRENCY": "4"},
    )
    assert parse_json(files_env)["concurrency"] == 4
    files_cli = invoke(
        ["files", "duplicates", str(scan), "--concurrency", "5", "--json"],
        env={"HEYBE_FILES_CONCURRENCY": "4"},
    )
    assert parse_json(files_cli)["concurrency"] == 5


def test_config_edit_with_fake_editor(invoke, app_paths, tmp_path, make_executable):
    marker = tmp_path / "marker.txt"
    editor = make_executable(
        "fake-editor",
        'printf "%s" "$1" > "$EDITOR_MARKER"\nexit 0\n',
    )
    result = invoke(
        ["config", "edit"],
        env={"EDITOR": str(editor), "EDITOR_MARKER": str(marker)},
    )
    assert result.exit_code == 0
    assert marker.read_text(encoding="utf-8") == str(app_paths.config_file)
    assert app_paths.config_file.exists()

    no_editor = invoke(["config", "edit"], env={"EDITOR": "", "VISUAL": ""})
    assert no_editor.exit_code == 2
    assert "No editor" in no_editor.stderr

    no_input = invoke(["config", "edit", "--no-input"], env={"EDITOR": str(editor)})
    assert no_input.exit_code == 2

    dry_run = invoke(["config", "edit", "--dry-run", "--json"], env={"EDITOR": str(editor)})
    assert dry_run.exit_code == 0
    payload = parse_json(dry_run)
    assert payload["dry_run"] is True
    assert payload["command"][0] == str(editor)

    json_error = invoke(["config", "edit", "--json"], env={"EDITOR": str(editor)})
    assert json_error.exit_code == 2


def test_config_show_with_custom_path(invoke, tmp_path):
    custom = tmp_path / "custom.toml"
    custom.write_text("[scripts]\ndefault_timeout = 42\n", encoding="utf-8")
    result = invoke(["config", "show", "--json", "--config", str(custom)])
    assert result.exit_code == 0
    assert parse_json(result)["scripts"]["default_timeout"] == 42


def test_config_set_and_unset_update_file(invoke, app_paths, tmp_path):
    music = tmp_path / "music"
    result = invoke(["config", "set", "music.library", str(music)])
    assert result.exit_code == 0, result.stderr
    assert "Set music.library" in result.stdout

    raw = tomllib.loads(app_paths.config_file.read_text(encoding="utf-8"))
    assert raw["music"]["library"] == str(music)

    assert invoke(["config", "set", "tools.ffmpeg", "/opt/ffmpeg"]).exit_code == 0
    assert invoke(["config", "set", "media.concurrency", "4"]).exit_code == 0
    assert invoke(["config", "set", "notify.discord_timeout", "2.5"]).exit_code == 0
    raw = tomllib.loads(app_paths.config_file.read_text(encoding="utf-8"))
    assert raw["tools"]["ffmpeg"] == "/opt/ffmpeg"
    assert raw["media"]["concurrency"] == 4
    assert isinstance(raw["media"]["concurrency"], int)
    assert raw["notify"]["discord_timeout"] == 2.5

    shown = parse_json(invoke(["config", "show", "--json"]))
    assert shown["music"]["library"] == str(music)
    assert shown["tools"]["ffmpeg"] == "/opt/ffmpeg"

    unchanged = parse_json(invoke(["config", "set", "music.library", str(music), "--json"]))
    assert unchanged["changed"] is False

    unset = invoke(["config", "unset", "tools.ffmpeg"])
    assert unset.exit_code == 0, unset.stderr
    assert "Unset tools.ffmpeg" in unset.stdout
    raw = tomllib.loads(app_paths.config_file.read_text(encoding="utf-8"))
    assert "ffmpeg" not in raw.get("tools", {})

    again = parse_json(invoke(["config", "unset", "tools.ffmpeg", "--json"]))
    assert again["changed"] is False
    assert again["previous"] is None

    removed = invoke(["config", "unset", "music.library"])
    assert removed.exit_code == 0, removed.stderr
    raw = tomllib.loads(app_paths.config_file.read_text(encoding="utf-8"))
    assert "library" not in raw.get("music", {})
    assert parse_json(invoke(["config", "show", "--json"]))["music"]["library"] == "~/Music"


def test_config_set_validation_errors(invoke, app_paths):
    unknown = invoke(["config", "set", "music.volume", "80"])
    assert unknown.exit_code == 2
    assert "Unknown configuration key" in unknown.stderr
    assert "music.library" in unknown.stderr
    assert not app_paths.config_file.exists()

    invalid = invoke(["config", "set", "media.concurrency", "999"])
    assert invalid.exit_code == 2
    assert "media.concurrency" in invalid.stderr
    assert not app_paths.config_file.exists()

    empty = invoke(["config", "set", "music.library", "   "])
    assert empty.exit_code == 2
    assert "must not be empty" in empty.stderr

    empty_tool = invoke(["config", "set", "tools.ffmpeg", "  "])
    assert empty_tool.exit_code == 2
    assert "must not be empty" in empty_tool.stderr

    null_byte = invoke(["config", "set", "music.library", "bad\x00value"])
    assert null_byte.exit_code == 2
    assert "null bytes" in null_byte.stderr

    unknown_unset = invoke(["config", "unset", "music.volume"])
    assert unknown_unset.exit_code == 2
    assert "Unknown configuration key" in unknown_unset.stderr

    app_paths.config_file.parent.mkdir(parents=True, exist_ok=True)
    app_paths.config_file.write_text("[media]\nconcurrency = 3\n", encoding="utf-8")
    rejected = invoke(["config", "set", "media.concurrency", "0"])
    assert rejected.exit_code == 2
    raw = tomllib.loads(app_paths.config_file.read_text(encoding="utf-8"))
    assert raw["media"]["concurrency"] == 3

    app_paths.config_file.write_text("[music\n", encoding="utf-8")
    malformed = invoke(["config", "set", "music.library", "/tmp/music"])
    assert malformed.exit_code == 2
    assert "Invalid TOML" in malformed.stderr


def test_config_set_dry_run_and_secret_redaction(invoke, app_paths, tmp_path):
    cookie = tmp_path / "private" / "cookies.txt"
    cookie_text = str(cookie)
    config_path = app_paths.config_file

    dry = invoke(["config", "set", "music.cookie_file", cookie_text, "--dry-run", "--json"])
    assert dry.exit_code == 0, dry.stderr
    payload = parse_json(dry)
    assert payload == {
        "operation": "set",
        "key": "music.cookie_file",
        "value": "***",
        "previous": None,
        "changed": True,
        "path": str(config_path),
        "dry_run": True,
    }
    assert cookie_text not in dry.stdout
    assert not config_path.exists()

    human_dry = invoke(["config", "set", "music.library", "/tmp/music", "--dry-run"])
    assert human_dry.exit_code == 0, human_dry.stderr
    assert '[dry-run] Would set music.library = "/tmp/music"' in human_dry.stdout
    assert not config_path.exists()

    actual = invoke(["config", "set", "music.cookie_file", cookie_text, "--json"])
    assert actual.exit_code == 0, actual.stderr
    assert parse_json(actual)["value"] == "***"
    assert cookie_text not in actual.stdout
    raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    assert raw["music"]["cookie_file"] == cookie_text

    same = invoke(["config", "set", "music.cookie_file", cookie_text])
    assert same.exit_code == 0, same.stderr
    assert cookie_text not in same.stdout
    assert "***" in same.stdout

    dry_unset = invoke(["config", "unset", "music.cookie_file", "--dry-run", "--json"])
    assert dry_unset.exit_code == 0, dry_unset.stderr
    unset_payload = parse_json(dry_unset)
    assert unset_payload["previous"] == "***"
    assert cookie_text not in dry_unset.stdout
    raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    assert raw["music"]["cookie_file"] == cookie_text

    actual_unset = invoke(["config", "unset", "music.cookie_file", "--json"])
    assert actual_unset.exit_code == 0, actual_unset.stderr
    unset_payload = parse_json(actual_unset)
    assert unset_payload["previous"] == "***"
    assert unset_payload["changed"] is True
    assert cookie_text not in actual_unset.stdout
    raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    assert "cookie_file" not in raw.get("music", {})


def test_config_set_custom_config_path(invoke, tmp_path):
    custom = tmp_path / "custom.toml"
    result = invoke(["config", "set", "music.library", "/custom/music", "--config", str(custom)])
    assert result.exit_code == 0, result.stderr
    raw = tomllib.loads(custom.read_text(encoding="utf-8"))
    assert raw["music"]["library"] == "/custom/music"


def test_config_set_music_device_settings(invoke, app_paths, tmp_path):
    device = tmp_path / "Shokz"
    result = invoke(["config", "set", "music.device_path", str(device)])
    assert result.exit_code == 0, result.stderr
    folder_result = invoke(["config", "set", "music.device_folder", "Music"])
    assert folder_result.exit_code == 0, folder_result.stderr
    raw = tomllib.loads(app_paths.config_file.read_text(encoding="utf-8"))
    assert raw["music"]["device_path"] == str(device)
    assert raw["music"]["device_folder"] == "Music"

    invalid = invoke(["config", "set", "music.device_folder", "../escape"])
    assert invalid.exit_code == 2
    assert "music.device_folder" in invalid.stderr
    invalid_path = invoke(["config", "set", "music.device_path", "bad\x00path"])
    assert invalid_path.exit_code == 2
    assert "music.device_path" in invalid_path.stderr


def test_examples_config_is_valid():
    example = Path(__file__).resolve().parents[1] / "examples" / "config.toml"
    if not example.exists():
        pytest.skip("examples/config.toml not created yet")
    config = load_config(example, env={})
    assert isinstance(config, HeybeConfig)
