"""Linux systemd user service and timer backend."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from heybe.core.errors import UsageError
from heybe.core.paths import AppPaths
from heybe.scheduler.backend import (
    CommandAction,
    FileAction,
    ScheduledJob,
    SchedulerBackend,
    SyncPlan,
)

_UNIT_PREFIX = "heybe-job-"
_MANAGED_FILE_RE = re.compile(r"^heybe-job-(.+)\.(service|timer)$")
_SAFE_EXEC_ARG_RE = re.compile(r"^[A-Za-z0-9_@+=:,./-]+$")


def _escape_systemd_text(value: str) -> str:
    cleaned = " ".join(value.replace("\r", " ").replace("\n", " ").split())
    return cleaned.replace("%", "%%")


def _systemd_exec_arg(arg: str) -> str:
    text = arg.replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$")
    if arg and _SAFE_EXEC_ARG_RE.fullmatch(arg) and "%" not in arg and "$" not in arg:
        return arg
    return f'"{text}"'


def _service_filename(job_name: str) -> str:
    return f"{_UNIT_PREFIX}{job_name}.service"


def _timer_filename(job_name: str) -> str:
    return f"{_UNIT_PREFIX}{job_name}.timer"


def render_service_unit(job: ScheduledJob, heybe_command: Sequence[str]) -> str:
    description = _escape_systemd_text(job.description.strip() or f"Heybe job {job.name}")
    exec_args = [
        *heybe_command,
        "--no-input",
        "--no-color",
        "jobs",
        "run",
        job.name,
    ]
    exec_start = " ".join(_systemd_exec_arg(str(part)) for part in exec_args)
    return (
        "[Unit]\n"
        f"Description=Heybe job: {description}\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={exec_start}\n"
    )


def render_timer_unit(job: ScheduledJob) -> str:
    description = _escape_systemd_text(job.description.strip() or job.name)
    return (
        "[Unit]\n"
        f"Description=Heybe timer for {description}\n"
        "\n"
        "[Timer]\n"
        f"OnCalendar={job.schedule.to_systemd_on_calendar()}\n"
        "Persistent=true\n"
        f"Unit={_service_filename(job.name)}\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


class SystemdBackend(SchedulerBackend):
    name = "systemd"

    def validate_job(self, job: ScheduledJob) -> None:
        job.schedule.validate_for_backend(self.name)
        if not job.name or any(char.isspace() for char in job.name):
            raise UsageError("Job names must not contain whitespace.")

    def plan_sync(
        self,
        jobs: Sequence[ScheduledJob],
        *,
        paths: AppPaths,
        heybe_command: Sequence[str],
    ) -> SyncPlan:
        unit_dir = paths.systemd_dir
        desired: dict[Path, tuple[str, str]] = {}
        for job in sorted(jobs, key=lambda item: item.name):
            if not job.enabled:
                continue
            desired[unit_dir / _service_filename(job.name)] = (
                render_service_unit(job, heybe_command),
                "service",
            )
            desired[unit_dir / _timer_filename(job.name)] = (
                render_timer_unit(job),
                "timer",
            )

        existing: dict[Path, str] = {}
        if unit_dir.exists():
            for entry in sorted(unit_dir.iterdir(), key=lambda item: item.name):
                if entry.is_symlink() or not entry.is_file():
                    continue
                if _MANAGED_FILE_RE.match(entry.name):
                    try:
                        existing[entry] = entry.read_text(encoding="utf-8")
                    except OSError:
                        existing[entry] = ""

        actions: list[FileAction] = []
        changed_timer_jobs: set[str] = set()
        for path in sorted(desired, key=lambda item: str(item)):
            content, kind = desired[path]
            if path not in existing:
                actions.append(FileAction("create", path, kind, content))
                if kind == "timer":
                    job_name = _MANAGED_FILE_RE.match(path.name)
                    if job_name:
                        changed_timer_jobs.add(job_name.group(1))
            elif existing[path] != content:
                actions.append(FileAction("update", path, kind, content))
                if kind == "timer":
                    job_name = _MANAGED_FILE_RE.match(path.name)
                    if job_name:
                        changed_timer_jobs.add(job_name.group(1))
        removed_jobs: set[str] = set()
        for path in sorted(set(existing) - set(desired), key=lambda item: str(item)):
            match = _MANAGED_FILE_RE.match(path.name)
            if match and match.group(2) == "timer":
                removed_jobs.add(match.group(1))
            kind = match.group(2) if match else "unit"
            actions.append(FileAction("remove", path, kind, None))

        pre_commands: list[CommandAction] = []
        for job_name in sorted(removed_jobs):
            pre_commands.append(
                CommandAction(
                    args=(
                        "systemctl",
                        "--user",
                        "disable",
                        "--now",
                        _timer_filename(job_name),
                    ),
                    purpose=f"Disable and stop timer for removed/disabled job '{job_name}'",
                )
            )

        post_commands: list[CommandAction] = []
        if actions:
            post_commands.append(
                CommandAction(
                    args=("systemctl", "--user", "daemon-reload"),
                    purpose="Reload systemd user units",
                )
            )
        for job_name in sorted(changed_timer_jobs):
            post_commands.append(
                CommandAction(
                    args=(
                        "systemctl",
                        "--user",
                        "enable",
                        "--now",
                        _timer_filename(job_name),
                    ),
                    purpose=f"Enable and start timer for job '{job_name}'",
                )
            )
        return SyncPlan(
            backend=self.name,
            actions=tuple(actions),
            pre_commands=tuple(pre_commands),
            post_commands=tuple(post_commands),
        )
