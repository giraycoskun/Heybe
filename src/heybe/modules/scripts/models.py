"""Validated models for scripts.toml."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCRIPT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_script_name(name: str) -> str:
    if not name or not SCRIPT_NAME_RE.fullmatch(name) or name in {".", ".."}:
        raise ValueError(
            "Script names must start with a letter or digit and contain only "
            "letters, digits, dots, underscores, and hyphens."
        )
    return name


def validate_env_key(key: str) -> str:
    if not ENV_KEY_RE.fullmatch(key):
        raise ValueError(f"Invalid environment variable name: {key!r}")
    return key


class ScriptDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = ""
    path: str
    interpreter: str | None = None
    working_directory: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    timeout: int | None = Field(default=None, ge=1, le=86_400)

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Script path must not be empty.")
        if "\x00" in value:
            raise ValueError("Script path must not contain null bytes.")
        return value

    @field_validator("interpreter")
    @classmethod
    def _validate_interpreter(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Interpreter must not be empty.")
        if any(char.isspace() for char in cleaned) or "\x00" in cleaned:
            raise ValueError("Interpreter must be a single executable name or path.")
        return cleaned

    @field_validator("working_directory")
    @classmethod
    def _validate_working_directory(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip() or "\x00" in value:
            raise ValueError("Working directory must not be empty.")
        return value

    @field_validator("env")
    @classmethod
    def _validate_env(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for key, raw in value.items():
            validate_env_key(key)
            text = str(raw)
            if "\x00" in text:
                raise ValueError(f"Environment value for {key} must not contain null bytes.")
            cleaned[key] = text
        return cleaned


class ScriptsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scripts: dict[str, ScriptDefinition] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_names(self) -> ScriptsFile:
        for name in self.scripts:
            validate_script_name(name)
        return self
