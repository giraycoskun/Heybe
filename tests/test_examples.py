"""Validate the example configuration files shipped with the repository."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from heybe.core.config import load_config
from heybe.modules.jobs.service import load_jobs
from heybe.modules.scripts.service import load_scripts

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _require(name: str) -> Path:
    path = EXAMPLES / name
    if not path.exists():
        pytest.skip(f"examples/{name} not created yet")
    return path


def test_example_config_is_valid():
    config = load_config(_require("config.toml"), env={})
    assert config.media.concurrency >= 1
    assert config.files.concurrency >= 1
    assert config.music.library == "~/Music"
    assert config.music.concurrency >= 1
    assert config.music.device_folder == "Heybe"
    assert config.notify.ntfy_server.startswith("https://")
    assert config.notify.ntfy_timeout > 0


def test_example_jobs_are_valid():
    jobs = load_jobs(_require("jobs.toml"))
    assert jobs
    for definition in jobs.values():
        assert definition.command
        assert definition.schedule


def test_example_scripts_are_valid():
    scripts = load_scripts(_require("scripts.toml"))
    assert scripts
    for definition in scripts.values():
        assert definition.path


def test_examples_parse_as_toml():
    for name in ("config.toml", "jobs.toml", "scripts.toml"):
        parsed = tomllib.loads(_require(name).read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)
