"""XDG-style filesystem paths used by Heybe."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


def _env_path(env: Mapping[str, str], key: str) -> Path | None:
    value = env.get(key, "").strip()
    if not value:
        return None
    return Path(value).expanduser()


def _home(env: Mapping[str, str]) -> Path:
    home = env.get("HOME", "").strip()
    return Path(home).expanduser() if home else Path.home()


@dataclass(frozen=True)
class AppPaths:
    """Resolved paths for configuration, data, state, and cache files."""

    config_base: Path
    config_file: Path
    jobs_file: Path
    scripts_file: Path
    data_dir: Path
    history_db: Path
    state_dir: Path
    logs_dir: Path
    locks_dir: Path
    cache_dir: Path
    systemd_dir: Path
    launchd_dir: Path

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        config_override: Path | None = None,
    ) -> AppPaths:
        env = os.environ if env is None else env
        home = _home(env)

        config_base = _env_path(env, "XDG_CONFIG_HOME") or home / ".config"
        config_dir = config_base / "heybe"
        config_file = (
            config_override.expanduser()
            if config_override is not None
            else _env_path(env, "HEYBE_CONFIG") or config_dir / "config.toml"
        )
        jobs_file = _env_path(env, "HEYBE_JOBS_FILE") or config_dir / "jobs.toml"
        scripts_file = _env_path(env, "HEYBE_SCRIPTS_FILE") or config_dir / "scripts.toml"

        data_base = _env_path(env, "XDG_DATA_HOME") or home / ".local" / "share"
        data_dir = data_base / "heybe"
        history_db = _env_path(env, "HEYBE_HISTORY_DB") or data_dir / "history.db"

        state_base = _env_path(env, "XDG_STATE_HOME") or home / ".local" / "state"
        state_dir = state_base / "heybe"
        logs_dir = _env_path(env, "HEYBE_LOGS_DIR") or state_dir / "logs"
        locks_dir = state_dir / "locks"

        cache_base = _env_path(env, "XDG_CACHE_HOME") or home / ".cache"
        cache_dir = _env_path(env, "HEYBE_CACHE_DIR") or cache_base / "heybe"

        systemd_dir = _env_path(env, "HEYBE_SYSTEMD_USER_DIR") or config_base / "systemd" / "user"
        launchd_dir = (
            _env_path(env, "HEYBE_LAUNCHD_AGENTS_DIR") or home / "Library" / "LaunchAgents"
        )

        return cls(
            config_base=config_base,
            config_file=config_file,
            jobs_file=jobs_file,
            scripts_file=scripts_file,
            data_dir=data_dir,
            history_db=history_db,
            state_dir=state_dir,
            logs_dir=logs_dir,
            locks_dir=locks_dir,
            cache_dir=cache_dir,
            systemd_dir=systemd_dir,
            launchd_dir=launchd_dir,
        )

    def as_dict(self) -> dict[str, str]:
        return {
            "config_file": str(self.config_file),
            "jobs_file": str(self.jobs_file),
            "scripts_file": str(self.scripts_file),
            "history_db": str(self.history_db),
            "logs_dir": str(self.logs_dir),
            "locks_dir": str(self.locks_dir),
            "cache_dir": str(self.cache_dir),
            "systemd_dir": str(self.systemd_dir),
            "launchd_dir": str(self.launchd_dir),
        }
