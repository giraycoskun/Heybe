"""Business logic for configuration management commands."""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from pathlib import Path

from heybe.core.config import (
    DEFAULT_CONFIG_TOML,
    DEFAULT_JOBS_TOML,
    DEFAULT_SCRIPTS_TOML,
    HeybeConfig,
    config_to_dict,
    config_to_toml,
    validate_config_file,
)
from heybe.core.errors import ConfigurationError
from heybe.core.paths import AppPaths
from heybe.core.process import ProcessResult, ProcessRunner
from heybe.storage.toml import atomic_write_text


def init_config_files(
    paths: AppPaths,
    *,
    force: bool = False,
    include_jobs: bool = False,
    include_scripts: bool = False,
    dry_run: bool = False,
) -> list[Path]:
    """Initialize requested configuration files without clobbering existing ones."""

    targets: list[tuple[Path, str, str]] = [
        (paths.config_file, DEFAULT_CONFIG_TOML, "Configuration file")
    ]
    if include_jobs:
        targets.append((paths.jobs_file, DEFAULT_JOBS_TOML, "Jobs file"))
    if include_scripts:
        targets.append((paths.scripts_file, DEFAULT_SCRIPTS_TOML, "Scripts file"))
    for path, _template, label in targets:
        if path.exists() and not force:
            raise ConfigurationError(
                f"{label} already exists: {path}",
                hint="Use --force to overwrite it.",
            )
    created: list[Path] = []
    for path, template, _label in targets:
        if not dry_run:
            atomic_write_text(path, template)
        created.append(path)
    return created


def show_config(
    path: Path, env: Mapping[str, str] | None
) -> tuple[HeybeConfig, dict[str, object], str]:
    from heybe.core.config import load_config

    config = load_config(path, env)
    return config, config_to_dict(config), config_to_toml(config)


def validate_config(path: Path, env: Mapping[str, str] | None) -> HeybeConfig:
    return validate_config_file(path, env)


def edit_config(
    paths: AppPaths,
    env: Mapping[str, str],
    runner: ProcessRunner,
    *,
    dry_run: bool = False,
    no_input: bool = False,
    json_output: bool = False,
) -> ProcessResult:
    if no_input:
        raise ConfigurationError(
            "Cannot open an editor with --no-input.",
            hint="Edit the configuration file directly instead.",
        )
    if json_output and not dry_run:
        raise ConfigurationError(
            "Cannot open an interactive editor while --json is enabled.",
            hint="Use --dry-run to preview the editor command.",
        )
    editor = (env.get("VISUAL") or env.get("EDITOR") or "").strip()
    if not editor:
        raise ConfigurationError(
            "No editor is configured.",
            hint="Set $VISUAL or $EDITOR to your preferred editor command.",
        )
    try:
        editor_parts = shlex.split(editor)
    except ValueError as exc:
        raise ConfigurationError(f"Could not parse editor command {editor!r}: {exc}") from exc
    if not editor_parts:
        raise ConfigurationError("No editor is configured.")
    if not dry_run and not paths.config_file.exists():
        atomic_write_text(paths.config_file, DEFAULT_CONFIG_TOML)
    command = [*editor_parts, str(paths.config_file)]
    return runner.run(
        command,
        capture=False,
        inherit_stdio=True,
        dry_run=dry_run,
        check=not dry_run,
    )
