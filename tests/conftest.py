"""Shared pytest fixtures and helpers."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from heybe.cli import app
from heybe.core.paths import AppPaths

_CLEAR_ENV_KEYS = (
    "HEYBE_CONFIG",
    "HEYBE_JOBS_FILE",
    "HEYBE_SCRIPTS_FILE",
    "HEYBE_HISTORY_DB",
    "HEYBE_LOGS_DIR",
    "HEYBE_CACHE_DIR",
    "HEYBE_SYSTEMD_USER_DIR",
    "HEYBE_LAUNCHD_AGENTS_DIR",
    "HEYBE_SCHEDULER_BACKEND",
    "HEYBE_VERBOSE",
    "HEYBE_QUIET",
    "HEYBE_JSON",
    "HEYBE_NO_COLOR",
    "HEYBE_NO_INPUT",
    "HEYBE_DRY_RUN",
    "HEYBE_DISCORD_WEBHOOK_URL",
    "DISCORD_WEBHOOK_URL",
    "HEYBE_NOTIFY_NTFY_SERVER",
    "HEYBE_NOTIFY_NTFY_TOPIC",
    "HEYBE_NOTIFY_NTFY_TIMEOUT",
    "NO_COLOR",
    "HEYBE_MUSIC_LIBRARY",
    "HEYBE_MUSIC_COOKIE_FILE",
    "HEYBE_MUSIC_CONCURRENCY",
    "HEYBE_MUSIC_DEVICE_PATH",
    "HEYBE_MUSIC_DEVICE_FOLDER",
    "HEYBE_FILES_CONCURRENCY",
    "HEYBE_TOOLS_FFMPEG",
    "HEYBE_TOOLS_FFPROBE",
    "HEYBE_TOOLS_SPOTDL",
    "HEYBE_EXECUTABLE",
)


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def xdg_env(tmp_path: Path) -> dict[str, str | None]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env: dict[str, str | None] = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
    }
    for key in _CLEAR_ENV_KEYS:
        env[key] = None
    return env


@pytest.fixture
def invoke(runner: CliRunner, xdg_env: dict[str, str | None]) -> Callable[..., Any]:
    def _invoke(
        args: list[str],
        *,
        env: Mapping[str, str | None] | None = None,
        input: str | bytes | None = None,
        color: bool = False,
    ) -> Any:
        merged = dict(xdg_env)
        if env:
            merged.update(env)
        return runner.invoke(app, args, env=merged, input=input, color=color)

    return _invoke


@pytest.fixture
def app_paths(xdg_env: dict[str, str | None]) -> AppPaths:
    env = {key: value for key, value in xdg_env.items() if isinstance(value, str)}
    return AppPaths.from_env(env)


def parse_json(result: Any) -> Any:
    return json.loads(result.stdout)


@pytest.fixture
def make_executable(tmp_path: Path) -> Callable[[str, str], Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)

    def _make(name: str, body: str) -> Path:
        path = bin_dir / name
        content = body if body.startswith("#!") else "#!/bin/sh\n" + body
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)
        return path

    return _make
