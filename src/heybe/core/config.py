"""Configuration models, loading, validation, and environment overrides."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from heybe.core.errors import ConfigurationError
from heybe.core.redaction import redact_mapping
from heybe.storage.toml import atomic_write_text, dumps_toml


class MediaSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    concurrency: int = Field(default=2, ge=1, le=32)


class FilesSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    concurrency: int = Field(default=2, ge=1, le=32)


class MusicSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    library: str = "~/Music"
    cookie_file: str | None = None
    concurrency: int = Field(default=2, ge=1, le=32)
    device_path: str | None = None
    device_folder: str = "Heybe"

    @field_validator("library")
    @classmethod
    def _validate_library(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Music library path must not be empty.")
        if "\x00" in cleaned:
            raise ValueError("Music library path must not contain null bytes.")
        return cleaned

    @field_validator("cookie_file")
    @classmethod
    def _validate_cookie_file(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if "\x00" in cleaned:
            raise ValueError("Cookie file path must not contain null bytes.")
        return cleaned

    @field_validator("device_path")
    @classmethod
    def _validate_device_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if "\x00" in cleaned:
            raise ValueError("Music device path must not contain null bytes.")
        return cleaned

    @field_validator("device_folder")
    @classmethod
    def _validate_device_folder(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Device folder name must not be empty.")
        if len(cleaned) > 120:
            raise ValueError("Device folder name must be 120 characters or fewer.")
        if cleaned in {".", ".."} or cleaned.startswith("."):
            raise ValueError("Device folder name must not start with a dot or be '.' or '..'.")
        if any(char in cleaned for char in ("/", "\\")) or any(
            ord(char) < 32 or ord(char) == 127 for char in cleaned
        ):
            raise ValueError(
                "Device folder name must be a single folder name without path separators or "
                "control characters."
            )
        return cleaned


class NotifySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discord_timeout: float = Field(default=10.0, gt=0, le=300)
    ntfy_server: str = "https://ntfy.sh"
    ntfy_topic: str | None = None
    ntfy_timeout: float = Field(default=10.0, gt=0, le=300)

    @field_validator("ntfy_server")
    @classmethod
    def _validate_ntfy_server(cls, value: str) -> str:
        from heybe.core.errors import ConfigurationError
        from heybe.integrations.ntfy import validate_ntfy_server

        try:
            return validate_ntfy_server(value)
        except ConfigurationError as exc:
            raise ValueError(exc.message) from exc

    @field_validator("ntfy_topic")
    @classmethod
    def _validate_ntfy_topic(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        from heybe.core.errors import ConfigurationError
        from heybe.integrations.ntfy import validate_ntfy_topic

        try:
            return validate_ntfy_topic(cleaned)
        except ConfigurationError as exc:
            raise ValueError(exc.message) from exc


class JobsSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_timeout: int = Field(default=300, ge=1, le=86_400)
    history_retention_days: int = Field(default=30, ge=1, le=3650)
    history_max_entries: int = Field(default=1000, ge=1, le=1_000_000)
    log_max_bytes: int = Field(default=1_048_576, ge=64, le=100_000_000)


class ScriptsSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_timeout: int = Field(default=300, ge=1, le=86_400)


class ToolsSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ffmpeg: str | None = None
    ffprobe: str | None = None
    spotdl: str | None = None

    @field_validator("ffmpeg", "ffprobe", "spotdl")
    @classmethod
    def _validate_tool_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Tool path must not be empty.")
        if "\x00" in cleaned:
            raise ValueError("Tool path must not contain null bytes.")
        return cleaned


class HeybeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media: MediaSettings = Field(default_factory=MediaSettings)
    files: FilesSettings = Field(default_factory=FilesSettings)
    music: MusicSettings = Field(default_factory=MusicSettings)
    notify: NotifySettings = Field(default_factory=NotifySettings)
    jobs: JobsSettings = Field(default_factory=JobsSettings)
    scripts: ScriptsSettings = Field(default_factory=ScriptsSettings)
    tools: ToolsSettings = Field(default_factory=ToolsSettings)


_ENV_OVERRIDES: dict[str, tuple[tuple[str, ...], str]] = {
    "HEYBE_MEDIA_CONCURRENCY": (("media", "concurrency"), "int"),
    "HEYBE_FILES_CONCURRENCY": (("files", "concurrency"), "int"),
    "HEYBE_MUSIC_LIBRARY": (("music", "library"), "str"),
    "HEYBE_MUSIC_COOKIE_FILE": (("music", "cookie_file"), "str"),
    "HEYBE_MUSIC_CONCURRENCY": (("music", "concurrency"), "int"),
    "HEYBE_MUSIC_DEVICE_PATH": (("music", "device_path"), "str"),
    "HEYBE_MUSIC_DEVICE_FOLDER": (("music", "device_folder"), "str"),
    "HEYBE_NOTIFY_DISCORD_TIMEOUT": (("notify", "discord_timeout"), "float"),
    "HEYBE_NOTIFY_NTFY_SERVER": (("notify", "ntfy_server"), "str"),
    "HEYBE_NOTIFY_NTFY_TOPIC": (("notify", "ntfy_topic"), "str"),
    "HEYBE_NOTIFY_NTFY_TIMEOUT": (("notify", "ntfy_timeout"), "float"),
    "HEYBE_JOBS_DEFAULT_TIMEOUT": (("jobs", "default_timeout"), "int"),
    "HEYBE_JOBS_HISTORY_RETENTION_DAYS": (("jobs", "history_retention_days"), "int"),
    "HEYBE_JOBS_HISTORY_MAX_ENTRIES": (("jobs", "history_max_entries"), "int"),
    "HEYBE_JOBS_LOG_MAX_BYTES": (("jobs", "log_max_bytes"), "int"),
    "HEYBE_SCRIPTS_DEFAULT_TIMEOUT": (("scripts", "default_timeout"), "int"),
    "HEYBE_TOOLS_FFMPEG": (("tools", "ffmpeg"), "str"),
    "HEYBE_TOOLS_FFPROBE": (("tools", "ffprobe"), "str"),
    "HEYBE_TOOLS_SPOTDL": (("tools", "spotdl"), "str"),
}

DEFAULT_CONFIG_TOML = """# Heybe configuration
# Values below are the built-in defaults. Edit and run `heybe config validate`,
# or update individual keys with `heybe config set KEY VALUE`.

[media]
# Number of media files processed concurrently.
concurrency = 2

[files]
# Number of duplicate-file candidates hashed concurrently.
concurrency = 2

[music]
# Root folder for spotDL playlist folders and library-wide sync.
library = "~/Music"
# Optional cookies.txt exported from https://music.youtube.com for spotDL.
# cookie_file = "~/cookies.txt"
# Concurrent workers for `music sync-all` and `music sync-device`.
concurrency = 2
# Optional mounted storage root for Shokz/MP3-mode device sync.
# device_path = "/Volumes/OpenSwim"
# Managed folder inside music.device_path used by `music sync-device`.
device_folder = "Heybe"

[notify]
# HTTP timeout in seconds for Discord webhook requests.
discord_timeout = 10.0
# Base URL for ntfy push notifications and task-completion notifications.
ntfy_server = "https://ntfy.sh"
# Optional ntfy topic; required for `notify ntfy` and `--notify`.
# ntfy_topic = "heybe-alerts"
# HTTP timeout in seconds for ntfy requests.
ntfy_timeout = 10.0

[jobs]
# Default timeout in seconds for a job when jobs.toml omits `timeout`.
default_timeout = 300
# Delete history rows (and referenced logs) older than this many days.
history_retention_days = 30
# Keep at most this many history rows.
history_max_entries = 1000
# Maximum bytes stored in a single job log file.
log_max_bytes = 1048576

[scripts]
# Default timeout in seconds for registered scripts.
default_timeout = 300

[tools]
# Optional explicit paths to external binaries. Leave commented to use PATH.
# ffmpeg = "/usr/local/bin/ffmpeg"
# ffprobe = "/usr/local/bin/ffprobe"
# spotdl = "/usr/local/bin/spotdl"
"""

DEFAULT_JOBS_TOML = """# Heybe scheduled jobs
# Define jobs under [jobs.<name>] tables. See docs/jobs.md.
# Example:
#
# [jobs.disk-report]
# description = "Daily disk report"
# command = ["system", "disk"]
# schedule = "0 9 * * *"
# enabled = true
# timeout = 60
# prevent_overlap = true
"""

DEFAULT_SCRIPTS_TOML = """# Heybe custom scripts
# Define scripts under [scripts.<name>] tables or use `heybe scripts add`.
# See examples/scripts.toml.
"""


def _format_pydantic_errors(exc: ValidationError) -> str:
    lines: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ())) or "<root>"
        lines.append(f"{location}: {error.get('msg', 'invalid value')}")
    return "; ".join(lines)


def _set_nested(data: dict[str, Any], keys: tuple[str, ...], value: Any) -> None:
    current = data
    for key in keys[:-1]:
        existing = current.get(key)
        if existing is None:
            existing = {}
            current[key] = existing
        if not isinstance(existing, dict):
            raise ConfigurationError(
                f"Invalid configuration: expected a table at '{key}' while applying environment overrides."
            )
        current = existing
    current[keys[-1]] = value


def _env_value(raw: str, value_type: str) -> Any:
    if value_type == "int":
        try:
            return int(raw)
        except ValueError as exc:
            raise ConfigurationError(f"Expected an integer value, got {raw!r}.") from exc
    if value_type == "float":
        try:
            return float(raw)
        except ValueError as exc:
            raise ConfigurationError(f"Expected a numeric value, got {raw!r}.") from exc
    return raw


def load_config_data(path: Path) -> dict[str, Any]:
    """Load raw TOML configuration data without applying environment overrides."""

    if not path.exists():
        return {}
    if not path.is_file():
        raise ConfigurationError(f"Configuration path is not a file: {path}")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigurationError(f"Invalid TOML in {path}: {exc}") from exc
    except OSError as exc:
        raise ConfigurationError(f"Could not read configuration {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigurationError(f"Configuration root must be a table: {path}")
    return dict(raw)


def validate_config_data(data: Mapping[str, Any], *, source: str) -> HeybeConfig:
    """Validate configuration mapping data and raise a clear Heybe error."""

    try:
        return HeybeConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigurationError(
            f"Invalid configuration in {source}: {_format_pydantic_errors(exc)}"
        ) from exc


def load_config(path: Path, env: Mapping[str, str] | None = None) -> HeybeConfig:
    """Load TOML config, apply environment overrides, and validate."""

    env = os.environ if env is None else env
    data = load_config_data(path)

    for env_name, (keys, value_type) in _ENV_OVERRIDES.items():
        if env_name not in env:
            continue
        raw_value = env[env_name].strip()
        if not raw_value:
            continue
        try:
            value = _env_value(raw_value, value_type)
        except ConfigurationError as exc:
            raise ConfigurationError(f"{env_name}: {exc.message}") from exc
        _set_nested(data, keys, value)

    source = str(path) if path.exists() else "environment"
    return validate_config_data(data, source=source)


def config_to_dict(config: HeybeConfig) -> dict[str, Any]:
    """Return a JSON/TOML-friendly effective configuration mapping."""

    data = config.model_dump(mode="json", exclude_none=True)
    redacted = redact_mapping(data)
    assert isinstance(redacted, dict)
    return redacted


def config_to_toml(config: HeybeConfig) -> str:
    return dumps_toml(config_to_dict(config))


def init_text_file(path: Path, template: str, *, force: bool = False, label: str = "File") -> Path:
    if path.exists() and not force:
        raise ConfigurationError(
            f"{label} already exists: {path}",
            hint="Use --force to overwrite it.",
        )
    atomic_write_text(path, template)
    return path


def validate_config_file(path: Path, env: Mapping[str, str] | None = None) -> HeybeConfig:
    if not path.exists():
        raise ConfigurationError(
            f"Configuration file does not exist: {path}",
            hint="Run 'heybe config init' to create it.",
        )
    return load_config(path, env)
