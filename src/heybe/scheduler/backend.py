"""Scheduler backend abstraction, sync plans, and backend selection."""

from __future__ import annotations

import os
import platform
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from heybe.core.errors import ConfigurationError, UsageError
from heybe.core.paths import AppPaths
from heybe.core.process import ProcessRunner
from heybe.core.redaction import format_command, redact_args
from heybe.scheduler.cron import CronSchedule
from heybe.storage.toml import atomic_write_text


@dataclass(frozen=True)
class ScheduledJob:
    name: str
    description: str
    command: tuple[str, ...]
    schedule: CronSchedule
    enabled: bool = True
    timeout: int = 300
    prevent_overlap: bool = True


@dataclass(frozen=True)
class FileAction:
    action: Literal["create", "update", "remove"]
    path: Path
    kind: str
    content: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "path": str(self.path),
            "kind": self.kind,
        }


@dataclass(frozen=True)
class CommandAction:
    args: tuple[str, ...]
    purpose: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": redact_args(list(self.args)),
            "display": format_command(self.args),
            "purpose": self.purpose,
        }


@dataclass(frozen=True)
class SyncPlan:
    backend: str
    actions: tuple[FileAction, ...]
    pre_commands: tuple[CommandAction, ...]
    post_commands: tuple[CommandAction, ...]


@dataclass(frozen=True)
class SyncReport:
    backend: str
    dry_run: bool
    actions: tuple[FileAction, ...]
    pre_commands: tuple[CommandAction, ...]
    post_commands: tuple[CommandAction, ...]

    @property
    def commands(self) -> tuple[CommandAction, ...]:
        return (*self.pre_commands, *self.post_commands)

    @property
    def changed(self) -> bool:
        return bool(self.actions or self.pre_commands or self.post_commands)

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "dry_run": self.dry_run,
            "changed": self.changed,
            "actions": [action.to_dict() for action in self.actions],
            "commands": [command.to_dict() for command in self.commands],
        }


class SchedulerBackend(ABC):
    """Native scheduler backend interface."""

    name: str

    @abstractmethod
    def validate_job(self, job: ScheduledJob) -> None:
        raise NotImplementedError

    @abstractmethod
    def plan_sync(
        self,
        jobs: Sequence[ScheduledJob],
        *,
        paths: AppPaths,
        heybe_command: Sequence[str],
    ) -> SyncPlan:
        raise NotImplementedError

    def sync(
        self,
        jobs: Sequence[ScheduledJob],
        *,
        paths: AppPaths,
        heybe_command: Sequence[str],
        runner: ProcessRunner,
        dry_run: bool = False,
    ) -> SyncReport:
        plan = self.plan_sync(jobs, paths=paths, heybe_command=heybe_command)
        if not dry_run:
            for command in plan.pre_commands:
                runner.run(list(command.args), check=True)
            for action in plan.actions:
                if action.action == "remove":
                    action.path.unlink(missing_ok=True)
                else:
                    atomic_write_text(action.path, action.content or "")
            for command in plan.post_commands:
                runner.run(list(command.args), check=True)
        return SyncReport(
            backend=plan.backend,
            dry_run=dry_run,
            actions=plan.actions,
            pre_commands=plan.pre_commands,
            post_commands=plan.post_commands,
        )


def select_backend(
    *,
    platform_name: str | None = None,
    env: Mapping[str, str] | None = None,
) -> SchedulerBackend:
    from heybe.scheduler.launchd import LaunchdBackend
    from heybe.scheduler.systemd import SystemdBackend

    env_map = os.environ if env is None else env
    override = env_map.get("HEYBE_SCHEDULER_BACKEND", "").strip().lower()
    if override:
        if override == "systemd":
            return SystemdBackend()
        if override == "launchd":
            return LaunchdBackend()
        raise ConfigurationError(
            f"Invalid HEYBE_SCHEDULER_BACKEND value '{override}'.",
            hint="Use 'systemd' or 'launchd'.",
        )
    system = (platform_name or platform.system()).strip().lower()
    if system == "linux":
        return SystemdBackend()
    if system == "darwin":
        return LaunchdBackend()
    raise ConfigurationError(
        f"Scheduling is not supported on platform '{platform_name or platform.system()}'.",
        hint="Heybe supports systemd user timers on Linux and launchd user agents on macOS.",
    )


def validate_job_for_backend(backend: SchedulerBackend, job: ScheduledJob) -> None:
    try:
        backend.validate_job(job)
        job.schedule.validate_for_backend(backend.name)
    except UsageError as exc:
        raise UsageError(f"Job '{job.name}': {exc.message}", hint=exc.hint) from exc
