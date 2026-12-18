"""Business logic for job configuration, validation, and synchronization."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from heybe.core.errors import ConfigurationError, HeybeError, NotFoundError, UsageError
from heybe.core.paths import AppPaths
from heybe.core.process import ProcessRunner
from heybe.modules.jobs.models import (
    JobDefinition,
    JobsFile,
    job_to_dict,
    to_scheduled_job,
)
from heybe.scheduler.backend import (
    SchedulerBackend,
    SyncReport,
    select_backend,
)
from heybe.storage.history import HistoryStore
from heybe.storage.toml import atomic_write_text, dumps_toml


def _format_validation_errors(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ())) or "<root>"
        message = str(error.get("msg", "invalid value"))
        if message.startswith("Value error, "):
            message = message.removeprefix("Value error, ")
        parts.append(f"{location}: {message}")
    return "; ".join(parts)


def load_jobs(path: Path) -> dict[str, JobDefinition]:
    if not path.exists():
        return {}
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigurationError(f"Invalid TOML in {path}: {exc}") from exc
    except OSError as exc:
        raise ConfigurationError(f"Could not read jobs file {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigurationError(f"Jobs file root must be a table: {path}")
    try:
        parsed = JobsFile.model_validate(raw)
    except ValidationError as exc:
        raise ConfigurationError(
            f"Invalid jobs file {path}: {_format_validation_errors(exc)}"
        ) from exc
    return dict(parsed.jobs)


def save_jobs(path: Path, jobs: Mapping[str, JobDefinition]) -> None:
    entries: dict[str, Any] = {}
    for name in sorted(jobs):
        definition = jobs[name]
        data = definition.model_dump(exclude_none=True)
        if not data.get("description"):
            data.pop("description", None)
        entries[name] = data
    text = dumps_toml({"jobs": entries}) if entries else "# Heybe scheduled jobs\n"
    atomic_write_text(path, text)


def list_jobs(path: Path, *, default_timeout: int) -> list[dict[str, Any]]:
    jobs = load_jobs(path)
    return [job_to_dict(name, jobs[name], default_timeout=default_timeout) for name in sorted(jobs)]


def show_job(path: Path, name: str, *, default_timeout: int) -> dict[str, Any]:
    jobs = load_jobs(path)
    definition = jobs.get(name)
    if definition is None:
        raise NotFoundError(f"Job '{name}' is not defined.")
    return job_to_dict(name, definition, default_timeout=default_timeout)


def set_job_enabled(
    path: Path, name: str, enabled: bool, *, dry_run: bool = False
) -> tuple[JobDefinition, bool]:
    jobs = load_jobs(path)
    definition = jobs.get(name)
    if definition is None:
        raise NotFoundError(f"Job '{name}' is not defined.")
    if definition.enabled == enabled:
        return definition, False
    updated = definition.model_copy(update={"enabled": enabled})
    if not dry_run:
        jobs[name] = updated
        save_jobs(path, jobs)
    return updated, True


def validate_jobs(
    path: Path,
    *,
    default_timeout: int,
    backend: SchedulerBackend,
) -> dict[str, Any]:
    try:
        jobs = load_jobs(path)
    except ConfigurationError as exc:
        return {
            "valid": False,
            "path": str(path),
            "backend": backend.name,
            "job_count": 0,
            "jobs": [],
            "errors": [{"job": None, "message": exc.message}],
        }
    errors: list[dict[str, Any]] = []
    names = sorted(jobs)
    for name in names:
        definition = jobs[name]
        try:
            scheduled = to_scheduled_job(name, definition, default_timeout=default_timeout)
            backend.validate_job(scheduled)
        except HeybeError as exc:
            errors.append({"job": name, "message": exc.message})
    return {
        "valid": not errors,
        "path": str(path),
        "backend": backend.name,
        "job_count": len(names),
        "jobs": names,
        "errors": errors,
    }


def sync_jobs(
    paths: AppPaths,
    *,
    default_timeout: int,
    env: Mapping[str, str],
    runner: ProcessRunner,
    heybe_command: list[str] | tuple[str, ...],
    dry_run: bool = False,
) -> SyncReport:
    backend = select_backend(env=env)
    jobs = load_jobs(paths.jobs_file)
    scheduled = []
    for name in sorted(jobs):
        job = to_scheduled_job(name, jobs[name], default_timeout=default_timeout)
        try:
            backend.validate_job(job)
        except HeybeError as exc:
            raise UsageError(f"Job '{name}': {exc.message}", hint=exc.hint) from exc
        scheduled.append(job)
    return backend.sync(
        scheduled,
        paths=paths,
        heybe_command=list(heybe_command),
        runner=runner,
        dry_run=dry_run,
    )


def history_records(
    paths: AppPaths, *, limit: int = 20, job_name: str | None = None
) -> list[dict[str, Any]]:
    if limit < 1 or limit > 1000:
        raise UsageError("--limit must be between 1 and 1000.")
    if not paths.history_db.exists():
        return []
    store = HistoryStore(paths.history_db)
    return [record.to_dict() for record in store.list_records(limit=limit, job_name=job_name)]


def read_job_log(paths: AppPaths, name: str, *, execution_id: str | None = None) -> dict[str, Any]:
    if not paths.history_db.exists():
        raise NotFoundError(f"No logs found for job '{name}'.")
    store = HistoryStore(paths.history_db)
    if execution_id is not None:
        record = store.get(execution_id, job_name=name)
        if record is None:
            raise NotFoundError(f"Execution '{execution_id}' was not found for job '{name}'.")
    else:
        record = next(
            (item for item in store.list_records(limit=1000, job_name=name) if item.log_file),
            None,
        )
        if record is None:
            raise NotFoundError(f"No logs found for job '{name}'.")
    if not record.log_file:
        raise NotFoundError(f"No log file is recorded for execution '{record.id}' of job '{name}'.")
    log_path = Path(record.log_file)
    try:
        resolved = log_path.resolve()
        logs_root = paths.logs_dir.resolve()
        resolved.relative_to(logs_root)
    except (OSError, ValueError) as exc:
        raise NotFoundError(
            f"Recorded log file is outside the Heybe logs directory: {log_path}"
        ) from exc
    if not resolved.is_file():
        raise NotFoundError(f"Log file for execution '{record.id}' is missing.")
    try:
        content = resolved.read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"Could not read log file {resolved}: {exc}") from exc
    return {
        "job_name": name,
        "execution_id": record.id,
        "status": record.status,
        "started_at": record.started_at,
        "log_file": str(resolved),
        "content": content,
    }
