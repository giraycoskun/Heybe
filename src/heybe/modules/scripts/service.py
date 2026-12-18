"""Business logic for registering and running custom scripts."""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from heybe.core.errors import ConfigurationError, NotFoundError, UsageError
from heybe.core.process import ProcessResult, ProcessRunner
from heybe.core.redaction import redact_args, redact_mapping, redact_text, sensitive_argument_values
from heybe.modules.scripts.models import (
    ScriptDefinition,
    ScriptsFile,
    validate_env_key,
    validate_script_name,
)
from heybe.storage.toml import atomic_write_text, dumps_toml

_ENV_REFERENCE_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_MAX_TIMEOUT = 86_400


@dataclass(frozen=True)
class ScriptExecution:
    script: str
    command: tuple[str, ...]
    cwd: str | None
    timeout: int
    env_keys: tuple[str, ...]
    process: ProcessResult

    def to_dict(self) -> dict[str, Any]:
        secrets = sensitive_argument_values(self.command)
        return {
            "script": self.script,
            "command": redact_args(list(self.command)),
            "cwd": self.cwd,
            "timeout": self.timeout,
            "env_keys": list(self.env_keys),
            "dry_run": self.process.dry_run,
            "exit_code": self.process.returncode,
            "timed_out": self.process.timed_out,
            "cancelled": self.process.cancelled,
            "duration_seconds": round(self.process.duration_seconds, 3),
            "stdout": redact_text(self.process.stdout, extra_secrets=secrets),
            "stderr": redact_text(self.process.stderr, extra_secrets=secrets),
        }


def _format_validation_errors(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ())) or "<root>"
        parts.append(f"{location}: {error.get('msg', 'invalid value')}")
    return "; ".join(parts)


def load_scripts(path: Path) -> dict[str, ScriptDefinition]:
    if not path.exists():
        return {}
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigurationError(f"Invalid TOML in {path}: {exc}") from exc
    except OSError as exc:
        raise ConfigurationError(f"Could not read scripts file {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigurationError(f"Scripts file root must be a table: {path}")
    try:
        parsed = ScriptsFile.model_validate(raw)
    except ValidationError as exc:
        raise ConfigurationError(
            f"Invalid scripts file {path}: {_format_validation_errors(exc)}"
        ) from exc
    return dict(parsed.scripts)


def save_scripts(path: Path, scripts: Mapping[str, ScriptDefinition]) -> None:
    entries: dict[str, Any] = {}
    for name in sorted(scripts):
        data = scripts[name].model_dump(exclude_none=True)
        if not data.get("description"):
            data.pop("description", None)
        if not data.get("env"):
            data.pop("env", None)
        entries[name] = data
    text = dumps_toml({"scripts": entries}) if entries else "# Heybe custom scripts\n"
    atomic_write_text(path, text)


def script_to_dict(
    name: str, definition: ScriptDefinition, *, redact: bool = True
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": name,
        "description": definition.description,
        "path": definition.path,
        "interpreter": definition.interpreter,
        "working_directory": definition.working_directory,
        "env": dict(definition.env),
        "timeout": definition.timeout,
    }
    if redact:
        redacted = redact_mapping(data)
        assert isinstance(redacted, dict)
        return redacted
    return data


def _validate_env_value(key: str, value: str) -> None:
    if "\x00" in value:
        raise UsageError(f"Environment value for {key} must not contain null bytes.")
    without_refs = _ENV_REFERENCE_RE.sub("", value)
    if "${" in without_refs:
        raise UsageError(
            f"Malformed environment variable reference in {key}={value!r}.",
            hint="Use ${VARIABLE_NAME} with a valid environment variable name.",
        )


def parse_env_assignments(items: Sequence[str] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in items or ():
        if "=" not in item:
            raise UsageError(
                f"Invalid --env value '{item}'.",
                hint="Use KEY=VALUE, for example --env MODE=${DEPLOY_MODE}.",
            )
        key, value = item.split("=", 1)
        if not key:
            raise UsageError(f"Invalid --env value '{item}': missing variable name.")
        try:
            validate_env_key(key)
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
        _validate_env_value(key, value)
        result[key] = value
    return result


def _infer_interpreter(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix == ".py":
        return "python3"
    if suffix == ".sh":
        return "bash"
    return None


def _resolve_path(value: str, config_path: Path) -> Path:
    raw = Path(value).expanduser()
    if not raw.is_absolute():
        raw = config_path.parent / raw
    return raw.resolve()


def add_script(
    config_path: Path,
    *,
    name: str,
    path: str | Path,
    description: str = "",
    interpreter: str | None = None,
    working_directory: str | Path | None = None,
    env_items: Sequence[str] | None = None,
    timeout: int | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> ScriptDefinition:
    try:
        validate_script_name(name)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    scripts = load_scripts(config_path)
    if name in scripts and not force:
        raise UsageError(
            f"Script '{name}' is already registered.",
            hint="Use --force to replace it or remove it first.",
        )
    raw_path = Path(path).expanduser()
    if not raw_path.exists():
        raise NotFoundError(f"Script file does not exist: {raw_path}")
    if not raw_path.is_file():
        raise UsageError(f"Script path is not a file: {raw_path}")
    resolved_path = raw_path.resolve()

    cleaned_interpreter = interpreter.strip() if interpreter is not None else None
    if interpreter is not None and (
        not cleaned_interpreter or any(c.isspace() for c in cleaned_interpreter)
    ):
        raise UsageError("Interpreter must be a single executable name or path.")
    if cleaned_interpreter is None:
        cleaned_interpreter = _infer_interpreter(resolved_path)
        if cleaned_interpreter is None and not os.access(resolved_path, os.X_OK):
            raise UsageError(
                f"Script is not executable: {resolved_path}",
                hint="Pass --interpreter to specify how it should be run.",
            )

    resolved_working_dir: str | None = None
    if working_directory is not None:
        directory = Path(working_directory).expanduser()
        if not directory.exists():
            raise NotFoundError(f"Working directory does not exist: {directory}")
        if not directory.is_dir():
            raise UsageError(f"Working directory is not a directory: {directory}")
        resolved_working_dir = str(directory.resolve())

    env_map = parse_env_assignments(env_items)
    if timeout is not None and (timeout < 1 or timeout > _MAX_TIMEOUT):
        raise UsageError(f"Timeout must be between 1 and {_MAX_TIMEOUT} seconds.")

    definition = ScriptDefinition(
        description=description.strip(),
        path=str(resolved_path),
        interpreter=cleaned_interpreter,
        working_directory=resolved_working_dir,
        env=env_map,
        timeout=timeout,
    )
    scripts[name] = definition
    if not dry_run:
        save_scripts(config_path, scripts)
    return definition


def list_scripts(config_path: Path) -> list[dict[str, Any]]:
    scripts = load_scripts(config_path)
    return [script_to_dict(name, scripts[name], redact=True) for name in sorted(scripts)]


def show_script(config_path: Path, name: str) -> dict[str, Any]:
    scripts = load_scripts(config_path)
    definition = scripts.get(name)
    if definition is None:
        raise NotFoundError(f"Script '{name}' is not registered.")
    return script_to_dict(name, definition, redact=True)


def remove_script(
    config_path: Path, name: str, *, dry_run: bool = False
) -> tuple[ScriptDefinition, Path]:
    scripts = load_scripts(config_path)
    definition = scripts.get(name)
    if definition is None:
        raise NotFoundError(f"Script '{name}' is not registered.")
    del scripts[name]
    if not dry_run:
        save_scripts(config_path, scripts)
    return definition, _resolve_path(definition.path, config_path)


def _resolve_env_references(
    values: Mapping[str, str], env: Mapping[str, str], script_name: str
) -> dict[str, str]:
    resolved: dict[str, str] = {}

    def _replace(match: re.Match[str]) -> str:
        variable = match.group(1)
        if variable not in env:
            raise ConfigurationError(
                f"Environment variable '{variable}' referenced by script '{script_name}' is not set.",
                hint=f"Export {variable} before running the script.",
            )
        return env[variable]

    for key, raw in values.items():
        _validate_env_value(key, raw)
        resolved[key] = _ENV_REFERENCE_RE.sub(_replace, raw)
    return resolved


def build_script_command(
    config_path: Path,
    script_name: str,
    definition: ScriptDefinition,
    extra_args: Sequence[str] = (),
) -> tuple[list[str], Path, Path | None]:
    script_path = _resolve_path(definition.path, config_path)
    if not script_path.exists():
        raise NotFoundError(f"Registered script file does not exist: {script_path}")
    if not script_path.is_file():
        raise UsageError(f"Registered script path is not a file: {script_path}")

    working_dir: Path | None = None
    if definition.working_directory is not None:
        working_dir = _resolve_path(definition.working_directory, config_path)
        if not working_dir.exists():
            raise NotFoundError(f"Working directory does not exist: {working_dir}")
        if not working_dir.is_dir():
            raise UsageError(f"Working directory is not a directory: {working_dir}")

    interpreter = definition.interpreter
    if interpreter is None:
        interpreter = _infer_interpreter(script_path)
    if interpreter is not None:
        command = [interpreter, str(script_path), *[str(arg) for arg in extra_args]]
    else:
        if not os.access(script_path, os.X_OK):
            raise ConfigurationError(
                f"Script '{script_name}' is not executable and has no interpreter configured.",
                hint="Re-register it with --interpreter or make it executable.",
            )
        command = [str(script_path), *[str(arg) for arg in extra_args]]
    return command, script_path, working_dir


def run_script(
    config_path: Path,
    name: str,
    extra_args: Sequence[str] = (),
    *,
    runner: ProcessRunner,
    env: Mapping[str, str],
    default_timeout: int,
    timeout_override: int | None = None,
    dry_run: bool = False,
    cancel_event: Any = None,
    on_output: Callable[[str, str], None] | None = None,
) -> ScriptExecution:
    scripts = load_scripts(config_path)
    definition = scripts.get(name)
    if definition is None:
        raise NotFoundError(f"Script '{name}' is not registered.")
    command, _script_path, working_dir = build_script_command(
        config_path, name, definition, extra_args
    )
    effective_timeout = (
        timeout_override
        if timeout_override is not None
        else (definition.timeout if definition.timeout is not None else default_timeout)
    )
    if effective_timeout < 1 or effective_timeout > _MAX_TIMEOUT:
        raise UsageError(f"Timeout must be between 1 and {_MAX_TIMEOUT} seconds.")
    env_overrides = _resolve_env_references(definition.env, env, name)
    process = runner.run(
        command,
        cwd=working_dir,
        env=env_overrides,
        timeout=effective_timeout,
        dry_run=dry_run,
        check=False,
        cancel_event=cancel_event,
        on_output=on_output,
    )
    return ScriptExecution(
        script=name,
        command=tuple(command),
        cwd=str(working_dir) if working_dir is not None else None,
        timeout=effective_timeout,
        env_keys=tuple(sorted(env_overrides)),
        process=process,
    )


def process_exit_code(process: ProcessResult) -> int:
    if process.dry_run:
        return 0
    if process.timed_out:
        return 4
    if process.cancelled:
        return 130
    if process.returncode < 0:
        return 128 + abs(process.returncode)
    return process.returncode
