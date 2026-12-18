"""Business logic for configuration management commands."""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from heybe.core.config import (
    DEFAULT_CONFIG_TOML,
    DEFAULT_JOBS_TOML,
    DEFAULT_SCRIPTS_TOML,
    HeybeConfig,
    config_to_dict,
    config_to_toml,
    load_config_data,
    validate_config_data,
    validate_config_file,
)
from heybe.core.errors import ConfigurationError, UsageError
from heybe.core.paths import AppPaths
from heybe.core.process import ProcessResult, ProcessRunner
from heybe.core.redaction import redact_mapping
from heybe.storage.toml import atomic_write_text, dumps_toml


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


@dataclass(frozen=True)
class ConfigChange:
    operation: str
    key: str
    value: Any
    previous: Any
    changed: bool
    path: Path
    dry_run: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "key": self.key,
            "value": self.value,
            "previous": self.previous,
            "changed": self.changed,
            "path": str(self.path),
            "dry_run": self.dry_run,
        }


def configurable_keys() -> tuple[str, ...]:
    """Return the dotted configuration keys accepted by ``config set``."""

    defaults = HeybeConfig().model_dump()
    keys: list[str] = []
    for section, values in defaults.items():
        if isinstance(values, dict):
            keys.extend(f"{section}.{key}" for key in values)
    return tuple(keys)


def _parse_config_key(key: str) -> tuple[str, str]:
    cleaned = key.strip()
    parts = cleaned.split(".")
    if len(parts) == 2 and all(parts) and cleaned in configurable_keys():
        return parts[0], parts[1]
    raise UsageError(
        f"Unknown configuration key '{key}'.",
        hint=(
            "Use a dotted key such as music.library or tools.ffmpeg. "
            f"Valid keys: {', '.join(configurable_keys())}."
        ),
    )


def _redact_config_value(key: str, value: Any) -> Any:
    if value is None:
        return None
    redacted = redact_mapping({key: value})
    if isinstance(redacted, dict):
        return redacted.get(key)
    return None


def _write_config_data(path: Path, data: Mapping[str, Any]) -> None:
    text = dumps_toml(data) if data else "# Heybe configuration\n"
    atomic_write_text(path, text)


def set_config_value(path: Path, key: str, value: str, *, dry_run: bool = False) -> ConfigChange:
    """Validate and store one configuration value in config.toml."""

    section, field = _parse_config_key(key)
    dotted_key = f"{section}.{field}"
    if not value.strip():
        raise UsageError(
            f"Value for '{dotted_key}' must not be empty.",
            hint=f"Use 'heybe config unset {dotted_key}' to reset it.",
        )
    if "\x00" in value:
        raise ConfigurationError(f"Value for '{dotted_key}' must not contain null bytes.")

    data = load_config_data(path)
    validate_config_data(data, source=str(path))
    section_data = data.get(section)
    if section_data is None:
        section_data = {}
        data[section] = section_data
    if not isinstance(section_data, dict):
        raise ConfigurationError(
            f"Invalid configuration in {path}: expected a table at '{section}'."
        )

    present = field in section_data
    previous_raw = section_data.get(field)
    previous = _redact_config_value(dotted_key, previous_raw)
    section_data[field] = value
    candidate = validate_config_data(data, source=str(path))
    validated_value = getattr(getattr(candidate, section), field)
    section_data[field] = validated_value
    changed = not present or previous_raw != validated_value
    if changed and not dry_run:
        _write_config_data(path, data)
    return ConfigChange(
        operation="set",
        key=dotted_key,
        value=_redact_config_value(dotted_key, validated_value),
        previous=previous,
        changed=changed,
        path=path,
        dry_run=dry_run,
    )


def unset_config_value(path: Path, key: str, *, dry_run: bool = False) -> ConfigChange:
    """Remove one configuration value so its built-in default applies."""

    section, field = _parse_config_key(key)
    dotted_key = f"{section}.{field}"
    data = load_config_data(path)
    validate_config_data(data, source=str(path))
    section_data = data.get(section)
    if not isinstance(section_data, dict) or field not in section_data:
        return ConfigChange(
            operation="unset",
            key=dotted_key,
            value=None,
            previous=None,
            changed=False,
            path=path,
            dry_run=dry_run,
        )

    previous_raw = section_data.pop(field)
    if not section_data:
        data.pop(section, None)
    validate_config_data(data, source=str(path))
    if not dry_run:
        _write_config_data(path, data)
    return ConfigChange(
        operation="unset",
        key=dotted_key,
        value=None,
        previous=_redact_config_value(dotted_key, previous_raw),
        changed=True,
        path=path,
        dry_run=dry_run,
    )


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
