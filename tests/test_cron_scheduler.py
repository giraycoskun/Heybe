"""Tests for cron parsing and native scheduler backends."""

from __future__ import annotations

import plistlib
from collections.abc import Sequence
from typing import Any

import pytest

from heybe.core.errors import ConfigurationError, UsageError
from heybe.core.paths import AppPaths
from heybe.core.process import ProcessResult, ProcessRunner
from heybe.scheduler.backend import ScheduledJob, select_backend
from heybe.scheduler.cron import CronSchedule
from heybe.scheduler.launchd import LaunchdBackend, label_for_job, plist_filename, render_plist
from heybe.scheduler.systemd import (
    SystemdBackend,
    render_service_unit,
    render_timer_unit,
)


class FakeRunner(ProcessRunner):
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def run(self, command: Sequence[str], **kwargs: Any) -> ProcessResult:
        assert kwargs.get("check") is True
        self.commands.append([str(part) for part in command])
        return ProcessResult(
            command=tuple(str(part) for part in command),
            resolved_executable=str(command[0]),
            returncode=0,
            stdout="",
            stderr="",
            duration_seconds=0.0,
        )


def make_job(
    name: str = "disk-report",
    *,
    schedule: str = "0 9 * * *",
    enabled: bool = True,
    description: str = "Daily disk report",
    command: tuple[str, ...] = ("system", "disk"),
) -> ScheduledJob:
    return ScheduledJob(
        name=name,
        description=description,
        command=command,
        schedule=CronSchedule.parse(schedule),
        enabled=enabled,
        timeout=60,
        prevent_overlap=True,
    )


@pytest.fixture
def paths(xdg_env) -> AppPaths:
    env = {key: value for key, value in xdg_env.items() if isinstance(value, str)}
    return AppPaths.from_env(env)


# ---- cron parser ----


@pytest.mark.parametrize(
    "expression,kind,description",
    [
        ("* * * * *", "interval", "Every minute"),
        ("*/15 * * * *", "interval", "Every 15 minutes"),
        ("0 9 * * *", "daily", "Daily at 09:00"),
        ("30 18 * * 1", "weekly", "Weekly on Mon at 18:30"),
        ("0 9 * * 0", "weekly", "Weekly on Sun at 09:00"),
        ("0 9 * * 7", "weekly", "Weekly on Sun at 09:00"),
        ("0 9 * * SUN", "weekly", "Weekly on Sun at 09:00"),
        (" 0   9 * * * ", "daily", "Daily at 09:00"),
    ],
)
def test_cron_parse_supported(expression, kind, description):
    schedule = CronSchedule.parse(expression)
    assert schedule.kind == kind
    assert schedule.describe() == description
    schedule.validate_for_backend("systemd")
    schedule.validate_for_backend("launchd")


def test_cron_systemd_and_launchd_mapping():
    interval = CronSchedule.parse("*/15 * * * *")
    assert interval.to_systemd_on_calendar() == "*-*-* *:00/15:00"
    assert interval.to_launchd_schedule() == {"StartInterval": 900}

    every_minute = CronSchedule.parse("* * * * *")
    assert every_minute.to_systemd_on_calendar() == "*-*-* *:*:00"
    assert every_minute.to_launchd_schedule() == {"StartInterval": 60}

    daily = CronSchedule.parse("0 9 * * *")
    assert daily.to_systemd_on_calendar() == "*-*-* 09:00:00"
    assert daily.to_launchd_schedule() == {"StartCalendarInterval": {"Hour": 9, "Minute": 0}}

    weekly = CronSchedule.parse("30 18 * * 1")
    assert weekly.to_systemd_on_calendar() == "Mon *-*-* 18:30:00"
    assert weekly.to_launchd_schedule() == {
        "StartCalendarInterval": {"Weekday": 1, "Hour": 18, "Minute": 30}
    }

    sunday = CronSchedule.parse("0 9 * * 7")
    assert sunday.to_systemd_on_calendar() == "Sun *-*-* 09:00:00"
    assert sunday.to_launchd_schedule()["StartCalendarInterval"]["Weekday"] == 0


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "   ",
        "@daily",
        "* * * * * *",
        "0 9 * *",
        "*/7 * * * *",
        "60 9 * * *",
        "0 24 * * *",
        "0 9 1 * *",
        "0 9 * 1 *",
        "0 9 * * 8",
        "0 9 * * 1-5",
        "0 9 * * MON-FRI",
        "0 9 * * 1,3",
        "0 * * * *",
        "*/x * * * *",
    ],
)
def test_cron_parse_rejects_unsupported(expression):
    with pytest.raises(UsageError):
        CronSchedule.parse(expression)


def test_cron_rejection_messages_are_clear():
    with pytest.raises(UsageError) as exc_info:
        CronSchedule.parse("*/7 * * * *")
    assert "divide 60" in exc_info.value.message

    with pytest.raises(UsageError) as exc_info:
        CronSchedule.parse("* * * * * *")
    assert "5 cron fields" in exc_info.value.message

    with pytest.raises(UsageError) as exc_info:
        CronSchedule.parse("0 9 * * 1-5")
    assert "not supported" in exc_info.value.message

    with pytest.raises(UsageError) as exc_info:
        CronSchedule.parse("0 * * * *")
    assert "hourly" in exc_info.value.message

    with pytest.raises(UsageError):
        CronSchedule.parse("0 9 * * *").validate_for_backend("unknown")


# ---- backend selection ----


def test_select_backend_by_platform_and_override():
    assert select_backend(platform_name="Linux", env={}).name == "systemd"
    assert select_backend(platform_name="Darwin", env={}).name == "launchd"
    with pytest.raises(ConfigurationError):
        select_backend(platform_name="FreeBSD", env={})
    assert (
        select_backend(platform_name="Linux", env={"HEYBE_SCHEDULER_BACKEND": "launchd"}).name
        == "launchd"
    )
    assert (
        select_backend(platform_name="Darwin", env={"HEYBE_SCHEDULER_BACKEND": "SYSTEMD"}).name
        == "systemd"
    )
    with pytest.raises(ConfigurationError):
        select_backend(env={"HEYBE_SCHEDULER_BACKEND": "cron"})


# ---- systemd backend ----


def test_systemd_unit_rendering():
    job = make_job(description="Report 100% done\nnext line")
    service = render_service_unit(job, ["/opt/Heybe App/heybe"])
    assert "[Unit]" in service
    assert "[Service]" in service
    assert "Type=oneshot" in service
    assert 'ExecStart="/opt/Heybe App/heybe" --no-input --no-color jobs run disk-report' in service
    assert "Report 100%% done next line" in service
    assert "next line" in service

    timer = render_timer_unit(job)
    assert "OnCalendar=*-*-* 09:00:00" in timer
    assert "Persistent=true" in timer
    assert "Unit=heybe-job-disk-report.service" in timer
    assert "WantedBy=timers.target" in timer


def test_systemd_plan_and_sync_idempotent(paths):
    backend = SystemdBackend()
    job = make_job()
    plan = backend.plan_sync([job], paths=paths, heybe_command=["/usr/local/bin/heybe"])
    assert {action.action for action in plan.actions} == {"create"}
    assert {action.kind for action in plan.actions} == {"service", "timer"}
    assert plan.pre_commands == ()
    assert [command.args for command in plan.post_commands] == [
        ("systemctl", "--user", "daemon-reload"),
        ("systemctl", "--user", "enable", "--now", "heybe-job-disk-report.timer"),
    ]

    dry_runner = FakeRunner()
    dry_report = backend.sync(
        [job],
        paths=paths,
        heybe_command=["/usr/local/bin/heybe"],
        runner=dry_runner,
        dry_run=True,
    )
    assert dry_report.dry_run is True
    assert dry_report.changed is True
    assert dry_runner.commands == []
    assert not paths.systemd_dir.exists()

    runner = FakeRunner()
    report = backend.sync(
        [job],
        paths=paths,
        heybe_command=["/usr/local/bin/heybe"],
        runner=runner,
        dry_run=False,
    )
    assert report.changed is True
    service_path = paths.systemd_dir / "heybe-job-disk-report.service"
    timer_path = paths.systemd_dir / "heybe-job-disk-report.timer"
    assert service_path.exists() and timer_path.exists()
    assert (
        "ExecStart=/usr/local/bin/heybe --no-input --no-color jobs run disk-report"
        in service_path.read_text()
    )
    assert "OnCalendar=*-*-* 09:00:00" in timer_path.read_text()
    assert runner.commands == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", "heybe-job-disk-report.timer"],
    ]

    before_service = service_path.read_text()
    runner2 = FakeRunner()
    second = backend.sync(
        [job],
        paths=paths,
        heybe_command=["/usr/local/bin/heybe"],
        runner=runner2,
        dry_run=False,
    )
    assert second.changed is False
    assert second.actions == ()
    assert second.commands == ()
    assert runner2.commands == []
    assert service_path.read_text() == before_service


def test_systemd_update_and_remove_manage_only_owned_files(paths, make_executable):
    backend = SystemdBackend()
    job = make_job()
    paths.systemd_dir.mkdir(parents=True)
    unrelated = paths.systemd_dir / "other.service"
    unrelated.write_text("[Unit]\nDescription=other\n")
    stale_service_only = paths.systemd_dir / "heybe-job-stale.service"
    stale_service_only.write_text("old")
    runner = FakeRunner()
    backend.sync([job], paths=paths, heybe_command=["/bin/heybe"], runner=runner)
    assert stale_service_only.exists() is False
    assert unrelated.exists()
    assert runner.commands == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", "heybe-job-disk-report.timer"],
    ]

    updated_job = make_job(schedule="30 18 * * 1")
    update_runner = FakeRunner()
    update_report = backend.sync(
        [updated_job], paths=paths, heybe_command=["/bin/heybe"], runner=update_runner
    )
    assert {action.action for action in update_report.actions} == {"update"}
    assert (
        "OnCalendar=Mon *-*-* 18:30:00"
        in (paths.systemd_dir / "heybe-job-disk-report.timer").read_text()
    )
    assert update_runner.commands == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", "heybe-job-disk-report.timer"],
    ]

    disable_runner = FakeRunner()
    disabled_job = make_job(enabled=False)
    disabled_report = backend.sync(
        [disabled_job], paths=paths, heybe_command=["/bin/heybe"], runner=disable_runner
    )
    assert {action.action for action in disabled_report.actions} == {"remove"}
    assert not (paths.systemd_dir / "heybe-job-disk-report.service").exists()
    assert not (paths.systemd_dir / "heybe-job-disk-report.timer").exists()
    assert unrelated.exists()
    assert disable_runner.commands == [
        ["systemctl", "--user", "disable", "--now", "heybe-job-disk-report.timer"],
        ["systemctl", "--user", "daemon-reload"],
    ]


# ---- launchd backend ----


def test_launchd_plist_rendering():
    daily = make_job(description="Daily report")
    plist = plistlib.loads(render_plist(daily, ["/Applications/Heybe/bin/heybe"]).encode("utf-8"))
    assert plist["Label"] == "com.heybe.job.disk-report"
    assert plist["ProgramArguments"] == [
        "/Applications/Heybe/bin/heybe",
        "--no-input",
        "--no-color",
        "jobs",
        "run",
        "disk-report",
    ]
    assert plist["StartCalendarInterval"] == {"Hour": 9, "Minute": 0}
    assert plist["ProcessType"] == "Background"
    assert plist["Comment"] == "Daily report"
    assert label_for_job("x") == "com.heybe.job.x"
    assert plist_filename("x") == "com.heybe.job.x.plist"

    interval_plist = plistlib.loads(
        render_plist(make_job(schedule="*/10 * * * *"), ["/bin/heybe"]).encode("utf-8")
    )
    assert interval_plist["StartInterval"] == 600

    weekly_plist = plistlib.loads(
        render_plist(make_job(schedule="0 9 * * 5"), ["/bin/heybe"]).encode("utf-8")
    )
    assert weekly_plist["StartCalendarInterval"] == {
        "Weekday": 5,
        "Hour": 9,
        "Minute": 0,
    }


def test_launchd_plan_and_sync_idempotent(paths):
    backend = LaunchdBackend()
    job = make_job()
    plan = backend.plan_sync([job], paths=paths, heybe_command=["/bin/heybe"])
    assert len(plan.actions) == 1
    assert plan.actions[0].action == "create"
    assert plan.pre_commands == ()
    assert len(plan.post_commands) == 1
    plist_path = paths.launchd_dir / "com.heybe.job.disk-report.plist"
    assert plan.post_commands[0].args[:3] == (
        "launchctl",
        "bootstrap",
        f"gui/{__import__('os').getuid()}",
    )
    assert plan.post_commands[0].args[3] == str(plist_path)

    dry_runner = FakeRunner()
    dry_report = backend.sync(
        [job], paths=paths, heybe_command=["/bin/heybe"], runner=dry_runner, dry_run=True
    )
    assert dry_report.dry_run is True
    assert dry_report.changed is True
    assert dry_runner.commands == []
    assert not paths.launchd_dir.exists()

    runner = FakeRunner()
    report = backend.sync(
        [job], paths=paths, heybe_command=["/bin/heybe"], runner=runner, dry_run=False
    )
    assert report.changed is True
    assert plist_path.exists()
    assert runner.commands == [list(plan.post_commands[0].args)]

    runner2 = FakeRunner()
    second = backend.sync(
        [job], paths=paths, heybe_command=["/bin/heybe"], runner=runner2, dry_run=False
    )
    assert second.changed is False
    assert second.actions == ()
    assert second.commands == ()
    assert runner2.commands == []


def test_launchd_update_and_remove_manage_only_owned_files(paths):
    backend = LaunchdBackend()
    job = make_job()
    paths.launchd_dir.mkdir(parents=True)
    unrelated = paths.launchd_dir / "com.example.other.plist"
    unrelated.write_text("other")
    runner = FakeRunner()
    backend.sync([job], paths=paths, heybe_command=["/bin/heybe"], runner=runner)
    plist_path = paths.launchd_dir / "com.heybe.job.disk-report.plist"
    assert plist_path.exists()
    assert unrelated.exists()

    updated = make_job(schedule="30 18 * * 1")
    update_runner = FakeRunner()
    update_report = backend.sync(
        [updated], paths=paths, heybe_command=["/bin/heybe"], runner=update_runner
    )
    assert {action.action for action in update_report.actions} == {"update"}
    assert update_runner.commands[0][:2] == ["launchctl", "bootout"]
    assert update_runner.commands[1][:2] == ["launchctl", "bootstrap"]
    assert plistlib.loads(plist_path.read_bytes())["StartCalendarInterval"]["Hour"] == 18

    remove_runner = FakeRunner()
    remove_report = backend.sync(
        [], paths=paths, heybe_command=["/bin/heybe"], runner=remove_runner
    )
    assert {action.action for action in remove_report.actions} == {"remove"}
    assert not plist_path.exists()
    assert unrelated.exists()
    assert remove_runner.commands[0][:2] == ["launchctl", "bootout"]
    assert len(remove_runner.commands) == 1


def test_launchd_validate_job_rejects_long_label():
    job = make_job(name="x" * 250)
    with pytest.raises(UsageError):
        LaunchdBackend().validate_job(job)
