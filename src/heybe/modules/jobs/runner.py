"""Common internal job runner shared by manual and scheduled executions."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from heybe.core.clock import to_utc_iso, utc_now
from heybe.core.config import JobsSettings
from heybe.core.errors import HeybeError
from heybe.core.paths import AppPaths
from heybe.core.process import ProcessRunner
from heybe.core.redaction import (
    format_command,
    redact_args,
    redact_text,
    sensitive_argument_values,
)
from heybe.scheduler.backend import ScheduledJob
from heybe.storage.history import ExecutionRecord, HistoryStore
from heybe.storage.toml import atomic_write_text


@dataclass(frozen=True)
class JobRunResult:
    execution_id: str
    job_name: str
    status: str
    started_at: str
    ended_at: str
    duration_seconds: float
    exit_code: int | None
    error: str | None
    log_file: str | None
    command: tuple[str, ...]
    skipped: bool = False
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_id": self.execution_id,
            "job_name": self.job_name,
            "status": self.status,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_seconds": self.duration_seconds,
            "exit_code": self.exit_code,
            "error": self.error,
            "log_file": self.log_file,
            "command": redact_args(list(self.command)),
            "skipped": self.skipped,
            "dry_run": self.dry_run,
        }


@contextmanager
def job_lock(lock_path: Path) -> Generator[bool]:
    import fcntl

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    acquired = False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except BlockingIOError:
            acquired = False
        yield acquired
    finally:
        if acquired:
            with suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    marker = "\n... [truncated]\n"
    marker_bytes = marker.encode("utf-8")
    if max_bytes <= len(marker_bytes):
        return encoded[:max_bytes].decode("utf-8", "ignore")
    allowed = max_bytes - len(marker_bytes)
    return encoded[:allowed].decode("utf-8", "ignore") + marker


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def format_job_log(
    *,
    job_name: str,
    execution_id: str,
    started_at: str,
    ended_at: str,
    duration_seconds: float,
    status: str,
    exit_code: int | None,
    command: tuple[str, ...],
    stdout: str,
    stderr: str,
    error: str | None,
    max_bytes: int,
    extra_secrets: list[str],
) -> str:
    lines = [
        f"Job: {job_name}",
        f"Execution: {execution_id}",
        f"Started: {started_at}",
        f"Ended: {ended_at}",
        f"Duration: {duration_seconds:.3f}s",
        f"Status: {status}",
        f"Exit code: {exit_code if exit_code is not None else '-'}",
        f"Command: {format_command(command)}",
        "",
        "--- stdout ---",
        stdout.rstrip("\n"),
        "",
        "--- stderr ---",
        stderr.rstrip("\n"),
    ]
    if error:
        lines.extend(["", "--- error ---", error])
    content = "\n".join(lines) + "\n"
    sanitized = redact_text(content, extra_secrets=extra_secrets)
    return truncate_utf8(sanitized, max_bytes)


def _safe_unlink_log(logs_dir: Path, log_file: str) -> None:
    try:
        resolved = Path(log_file).resolve()
        logs_root = logs_dir.resolve()
        resolved.relative_to(logs_root)
    except (OSError, ValueError):
        return
    try:
        resolved.unlink(missing_ok=True)
    except OSError:
        return


def execute_job(
    job: ScheduledJob,
    *,
    paths: AppPaths,
    settings: JobsSettings,
    heybe_command: list[str] | tuple[str, ...],
    runner: ProcessRunner,
    dry_run: bool = False,
    on_output: Callable[[str, str], None] | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> JobRunResult:
    """Execute one configured job, recording history and sanitized logs."""

    full_command = [
        *[str(part) for part in heybe_command],
        "--no-input",
        "--no-color",
        *job.command,
    ]
    display_command = redact_args(full_command)
    extra_secrets = sensitive_argument_values(full_command)

    if dry_run:
        now = _as_utc(clock())
        timestamp = to_utc_iso(now)
        return JobRunResult(
            execution_id="dry-run",
            job_name=job.name,
            status="dry_run",
            started_at=timestamp,
            ended_at=timestamp,
            duration_seconds=0.0,
            exit_code=None,
            error=None,
            log_file=None,
            command=tuple(display_command),
            dry_run=True,
        )

    execution_id = uuid.uuid4().hex
    started_dt = _as_utc(clock())
    started_at = to_utc_iso(started_dt)
    history = HistoryStore(paths.history_db)
    lock_path = paths.locks_dir / f"{job.name}.lock"
    lock_context = job_lock(lock_path) if job.prevent_overlap else nullcontext(True)
    log_file_path = paths.logs_dir / "jobs" / job.name / f"{execution_id}.log"

    with lock_context as acquired:
        if not acquired:
            ended_dt = _as_utc(clock())
            ended_at = to_utc_iso(ended_dt)
            duration = max(0.0, (ended_dt - started_dt).total_seconds())
            error = "Skipped because another execution of this job is already running."
            record = ExecutionRecord(
                id=execution_id,
                job_name=job.name,
                started_at=started_at,
                ended_at=ended_at,
                duration_seconds=round(duration, 3),
                exit_code=None,
                status="skipped",
                error=error,
                log_file=None,
            )
            history.add(record)
            _prune_history(history, paths, settings)
            return JobRunResult(
                execution_id=execution_id,
                job_name=job.name,
                status="skipped",
                started_at=started_at,
                ended_at=ended_at,
                duration_seconds=round(duration, 3),
                exit_code=None,
                error=error,
                log_file=None,
                command=tuple(display_command),
                skipped=True,
            )

        process_error: str | None = None
        try:
            process = runner.run(
                full_command,
                timeout=job.timeout,
                check=False,
                on_output=on_output,
            )
        except HeybeError as exc:
            process_error = redact_text(exc.message, extra_secrets=extra_secrets)
            ended_dt = _as_utc(clock())
            ended_at = to_utc_iso(ended_dt)
            duration = max(0.0, (ended_dt - started_dt).total_seconds())
            status = "failed"
            exit_code: int | None = None
            error: str | None = process_error
            stdout = ""
            stderr = ""
        else:
            ended_dt = _as_utc(clock())
            ended_at = to_utc_iso(ended_dt)
            duration = max(0.0, (ended_dt - started_dt).total_seconds())
            stdout = process.stdout
            stderr = process.stderr
            if process.timed_out:
                status = "timeout"
                exit_code = 124
                error = f"Timed out after {job.timeout}s."
            elif process.cancelled:
                status = "failed"
                exit_code = 130
                error = "Execution was cancelled."
            elif process.returncode == 0:
                status = "success"
                exit_code = 0
                error = None
            else:
                status = "failed"
                exit_code = process.returncode
                detail_source = stderr.strip() or stdout.strip()
                detail = ""
                if detail_source:
                    last_line = detail_source.splitlines()[-1][:400]
                    detail = f": {redact_text(last_line, extra_secrets=extra_secrets)}"
                error = f"Process exited with code {process.returncode}{detail}"

        if error is not None:
            error = truncate_utf8(redact_text(error, extra_secrets=extra_secrets), 1000)
        duration = round(duration, 3)

        log_reference: str | None = None
        try:
            log_content = format_job_log(
                job_name=job.name,
                execution_id=execution_id,
                started_at=started_at,
                ended_at=ended_at,
                duration_seconds=duration,
                status=status,
                exit_code=exit_code,
                command=tuple(full_command),
                stdout=stdout,
                stderr=stderr,
                error=error,
                max_bytes=settings.log_max_bytes,
                extra_secrets=extra_secrets,
            )
            atomic_write_text(log_file_path, log_content, mode=0o600)
            log_reference = str(log_file_path)
        except OSError:
            log_reference = None

        record = ExecutionRecord(
            id=execution_id,
            job_name=job.name,
            started_at=started_at,
            ended_at=ended_at,
            duration_seconds=duration,
            exit_code=exit_code,
            status=status,
            error=error,
            log_file=log_reference,
        )
        history.add(record)
        _prune_history(history, paths, settings)
        return JobRunResult(
            execution_id=execution_id,
            job_name=job.name,
            status=status,
            started_at=started_at,
            ended_at=ended_at,
            duration_seconds=duration,
            exit_code=exit_code,
            error=error,
            log_file=log_reference,
            command=tuple(display_command),
            skipped=False,
        )


def _prune_history(history: HistoryStore, paths: AppPaths, settings: JobsSettings) -> None:
    try:
        removed_logs = history.prune(
            retention_days=settings.history_retention_days,
            max_entries=settings.history_max_entries,
        )
    except Exception:
        return
    for log_file in removed_logs:
        _safe_unlink_log(paths.logs_dir, log_file)


def job_run_exit_code(result: JobRunResult) -> int:
    if result.dry_run or result.status in {"success", "skipped"}:
        return 0
    if result.status == "timeout":
        return 4
    if result.exit_code is not None and result.exit_code != 0:
        if result.exit_code > 0:
            return result.exit_code
        return 128 + abs(result.exit_code)
    return 1
