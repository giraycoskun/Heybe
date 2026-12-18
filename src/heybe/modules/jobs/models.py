"""Validated models for jobs.toml."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from heybe.core.errors import UsageError
from heybe.core.redaction import redact_args
from heybe.scheduler.backend import ScheduledJob
from heybe.scheduler.cron import CronSchedule

JOB_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def validate_job_name(name: str) -> str:
    if not name or len(name) > 64 or not JOB_NAME_RE.fullmatch(name) or name in {".", ".."}:
        raise ValueError(
            "Job names must be 1-64 characters, start with a letter or digit, and "
            "contain only letters, digits, dots, underscores, and hyphens."
        )
    return name


class JobDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = ""
    command: list[str]
    schedule: str
    enabled: bool = True
    timeout: int | None = Field(default=None, ge=1, le=86_400)
    prevent_overlap: bool = True

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Description must not contain null bytes.")
        return value.strip()

    @field_validator("command")
    @classmethod
    def _validate_command(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("Job command must contain at least one Heybe argument.")
        cleaned: list[str] = []
        for entry in value:
            if not isinstance(entry, str) or entry == "":
                raise ValueError("Job command entries must be non-empty strings.")
            if "\x00" in entry:
                raise ValueError("Job command entries must not contain null bytes.")
            cleaned.append(entry)
        return cleaned

    @field_validator("schedule")
    @classmethod
    def _validate_schedule(cls, value: str) -> str:
        try:
            parsed = CronSchedule.parse(value)
        except UsageError as exc:
            raise ValueError(exc.message) from exc
        return parsed.expression


class JobsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jobs: dict[str, JobDefinition] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_names(self) -> JobsFile:
        for name in self.jobs:
            validate_job_name(name)
        return self


def to_scheduled_job(name: str, definition: JobDefinition, *, default_timeout: int) -> ScheduledJob:
    schedule = CronSchedule.parse(definition.schedule)
    return ScheduledJob(
        name=name,
        description=definition.description,
        command=tuple(definition.command),
        schedule=schedule,
        enabled=definition.enabled,
        timeout=definition.timeout if definition.timeout is not None else default_timeout,
        prevent_overlap=definition.prevent_overlap,
    )


def job_to_dict(name: str, definition: JobDefinition, *, default_timeout: int) -> dict[str, Any]:
    schedule = CronSchedule.parse(definition.schedule)
    return {
        "name": name,
        "description": definition.description,
        "command": redact_args(definition.command),
        "schedule": schedule.expression,
        "schedule_description": schedule.describe(),
        "enabled": definition.enabled,
        "timeout": definition.timeout if definition.timeout is not None else default_timeout,
        "prevent_overlap": definition.prevent_overlap,
    }
