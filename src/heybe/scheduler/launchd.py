"""macOS launchd user agent backend."""

from __future__ import annotations

import os
import plistlib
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

_LABEL_PREFIX = "com.heybe.job."
_MANAGED_FILE_RE = re.compile(r"^com\.heybe\.job\.(.+)\.plist$")


def label_for_job(job_name: str) -> str:
    return f"{_LABEL_PREFIX}{job_name}"


def plist_filename(job_name: str) -> str:
    return f"{label_for_job(job_name)}.plist"


def render_plist(job: ScheduledJob, heybe_command: Sequence[str]) -> str:
    program_arguments = [
        *heybe_command,
        "--no-input",
        "--no-color",
        "jobs",
        "run",
        job.name,
    ]
    schedule = job.schedule.to_launchd_schedule()
    payload: dict[str, object] = {
        "Label": label_for_job(job.name),
        "ProgramArguments": program_arguments,
        "ProcessType": "Background",
    }
    payload.update(schedule)
    if job.description.strip():
        payload["Comment"] = job.description.strip().replace("\n", " ")
    data = plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True)
    return data.decode("utf-8")


class LaunchdBackend(SchedulerBackend):
    name = "launchd"

    def validate_job(self, job: ScheduledJob) -> None:
        job.schedule.validate_for_backend(self.name)
        if not job.name or any(char.isspace() for char in job.name):
            raise UsageError("Job names must not contain whitespace.")
        label = label_for_job(job.name)
        if len(label.encode("utf-8")) > 255:
            raise UsageError("Job name is too long for a launchd label.")

    def plan_sync(
        self,
        jobs: Sequence[ScheduledJob],
        *,
        paths: AppPaths,
        heybe_command: Sequence[str],
    ) -> SyncPlan:
        agents_dir = paths.launchd_dir
        desired: dict[Path, str] = {}
        for job in sorted(jobs, key=lambda item: item.name):
            if not job.enabled:
                continue
            desired[agents_dir / plist_filename(job.name)] = render_plist(job, heybe_command)

        existing: dict[Path, str] = {}
        if agents_dir.exists():
            for entry in sorted(agents_dir.iterdir(), key=lambda item: item.name):
                if entry.is_symlink() or not entry.is_file():
                    continue
                if _MANAGED_FILE_RE.match(entry.name):
                    try:
                        existing[entry] = entry.read_text(encoding="utf-8")
                    except OSError:
                        existing[entry] = ""

        actions: list[FileAction] = []
        updated_or_created: set[str] = set()
        for path in sorted(desired, key=lambda item: str(item)):
            content = desired[path]
            match = _MANAGED_FILE_RE.match(path.name)
            job_name = match.group(1) if match else ""
            if path not in existing:
                actions.append(FileAction("create", path, "plist", content))
                if job_name:
                    updated_or_created.add(job_name)
            elif existing[path] != content:
                actions.append(FileAction("update", path, "plist", content))
                if job_name:
                    updated_or_created.add(job_name)

        removed_jobs: set[str] = set()
        for path in sorted(set(existing) - set(desired), key=lambda item: str(item)):
            actions.append(FileAction("remove", path, "plist", None))
            match = _MANAGED_FILE_RE.match(path.name)
            if match:
                removed_jobs.add(match.group(1))

        uid = os.getuid()
        pre_commands: list[CommandAction] = []
        for job_name in sorted(updated_or_created | removed_jobs):
            existing_path = agents_dir / plist_filename(job_name)
            if job_name in removed_jobs or existing_path in existing:
                pre_commands.append(
                    CommandAction(
                        args=(
                            "launchctl",
                            "bootout",
                            f"gui/{uid}",
                            str(existing_path),
                        ),
                        purpose=f"Unload existing launchd agent for job '{job_name}'",
                    )
                )
        post_commands: list[CommandAction] = []
        for job_name in sorted(updated_or_created):
            post_commands.append(
                CommandAction(
                    args=(
                        "launchctl",
                        "bootstrap",
                        f"gui/{uid}",
                        str(agents_dir / plist_filename(job_name)),
                    ),
                    purpose=f"Load launchd agent for job '{job_name}'",
                )
            )
        return SyncPlan(
            backend=self.name,
            actions=tuple(actions),
            pre_commands=tuple(pre_commands),
            post_commands=tuple(post_commands),
        )
