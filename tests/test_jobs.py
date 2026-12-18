"""Tests for jobs configuration, runner, locking, history, logs, and sync CLI."""

from __future__ import annotations

import os
import plistlib
import re
import time
from pathlib import Path

from heybe.modules.jobs import service as jobs_service
from heybe.modules.jobs.runner import job_lock
from heybe.storage.history import ExecutionRecord, HistoryStore
from tests.helpers import parse_json

UTC_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def write_jobs(app_paths, content: str) -> Path:
    app_paths.jobs_file.parent.mkdir(parents=True, exist_ok=True)
    app_paths.jobs_file.write_text(content, encoding="utf-8")
    return app_paths.jobs_file


def write_config(app_paths, content: str) -> Path:
    app_paths.config_file.parent.mkdir(parents=True, exist_ok=True)
    app_paths.config_file.write_text(content, encoding="utf-8")
    return app_paths.config_file


def make_fake_heybe(make_executable, tmp_path):
    args_file = tmp_path / "fake-heybe-args.txt"
    executable = make_executable(
        "fake-heybe",
        "#!/bin/sh\n"
        'printf "%s\\n" "$@" > "$FAKE_HEYBE_ARGS_FILE"\n'
        'echo "fake stdout $*"\n'
        'echo "fake stderr $*" >&2\n'
        'if [ -n "$FAKE_HEYBE_SLEEP" ]; then sleep "$FAKE_HEYBE_SLEEP"; fi\n'
        'exit "${FAKE_HEYBE_EXIT:-0}"\n',
    )
    env = {
        "HEYBE_EXECUTABLE": str(executable),
        "FAKE_HEYBE_ARGS_FILE": str(args_file),
    }
    return executable, args_file, env


SIMPLE_JOB = """[jobs.hello]
description = "Say hello"
command = ["dev", "uuid"]
schedule = "0 9 * * *"
enabled = true
timeout = 5
prevent_overlap = true
"""


def test_load_jobs_validation_errors(tmp_path):
    import pytest

    from heybe.core.errors import ConfigurationError

    bad_toml = tmp_path / "jobs.toml"
    bad_toml.write_text("[jobs\n", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        jobs_service.load_jobs(bad_toml)
    assert jobs_service.load_jobs(tmp_path / "missing.toml") == {}

    bad_toml.write_text(
        '[jobs."bad name"]\ncommand = ["dev"]\nschedule = "0 9 * * *"\n', encoding="utf-8"
    )
    with pytest.raises(ConfigurationError) as exc_info:
        jobs_service.load_jobs(bad_toml)
    assert "Job names" in exc_info.value.message

    bad_toml.write_text(
        '[jobs.unknown]\ncommand = ["dev"]\nschedule = "0 9 * * *"\nextra = 1\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError) as exc_info:
        jobs_service.load_jobs(bad_toml)
    assert "extra" in exc_info.value.message


def test_jobs_list_show_and_redaction(invoke, app_paths):
    write_jobs(
        app_paths,
        """[jobs.secret-job]
description = "Secret args"
command = ["notify", "discord", "hi", "--token", "supersecret"]
schedule = "*/15 * * * *"
enabled = true
prevent_overlap = false
""",
    )
    listed = invoke(["jobs", "list", "--json"])
    assert listed.exit_code == 0
    assert "supersecret" not in listed.stdout
    job = parse_json(listed)["jobs"][0]
    assert job["name"] == "secret-job"
    assert job["timeout"] == 300
    assert job["schedule_description"] == "Every 15 minutes"
    assert job["command"][-1] == "***"
    assert job["prevent_overlap"] is False

    human_list = invoke(["jobs", "list"])
    assert "supersecret" not in human_list.stdout
    shown = invoke(["jobs", "show", "secret-job", "--json"])
    assert shown.exit_code == 0
    assert "supersecret" not in shown.stdout
    assert parse_json(shown)["job"]["command"][-1] == "***"
    human_show = invoke(["jobs", "show", "secret-job"])
    assert human_show.exit_code == 0
    assert "supersecret" not in human_show.stdout
    assert invoke(["jobs", "show", "missing"]).exit_code == 1


def test_jobs_validate_command(invoke, app_paths):
    write_jobs(app_paths, SIMPLE_JOB)
    valid = invoke(["jobs", "validate", "--json"])
    assert valid.exit_code == 0
    payload = parse_json(valid)
    assert payload["valid"] is True
    assert payload["job_count"] == 1
    assert payload["jobs"] == ["hello"]
    assert payload["errors"] == []
    human = invoke(["jobs", "validate"])
    assert human.exit_code == 0
    assert "valid" in human.stdout.lower()

    write_jobs(
        app_paths,
        """[jobs.weird]
command = ["system", "disk"]
schedule = "0 9 * * 1-5"
""",
    )
    invalid = invoke(["jobs", "validate", "--json"])
    assert invalid.exit_code == 2
    bad_payload = parse_json(invalid)
    assert bad_payload["valid"] is False
    assert bad_payload["errors"][0]["job"] is None
    assert "Unsupported" in bad_payload["errors"][0]["message"]

    write_jobs(app_paths, "[jobs.hello]\ncommand = []\nschedule = '0 9 * * *'\n")
    invalid2 = invoke(["jobs", "validate"])
    assert invalid2.exit_code == 2
    assert "command" in invalid2.stderr.lower()


def test_jobs_enable_disable_and_dry_run(invoke, app_paths):
    write_jobs(app_paths, SIMPLE_JOB)
    disabled = invoke(["jobs", "disable", "hello", "--json"])
    assert disabled.exit_code == 0
    assert parse_json(disabled)["enabled"] is False
    assert parse_json(disabled)["changed"] is True
    loaded = jobs_service.load_jobs(app_paths.jobs_file)["hello"]
    assert loaded.enabled is False
    assert loaded.description == "Say hello"

    again = invoke(["jobs", "disable", "hello", "--json"])
    assert parse_json(again)["changed"] is False

    dry = invoke(["jobs", "enable", "hello", "--dry-run", "--json"])
    assert dry.exit_code == 0
    assert parse_json(dry)["dry_run"] is True
    assert jobs_service.load_jobs(app_paths.jobs_file)["hello"].enabled is False

    enabled = invoke(["jobs", "enable", "hello"])
    assert enabled.exit_code == 0
    assert "jobs sync" in enabled.stdout
    assert jobs_service.load_jobs(app_paths.jobs_file)["hello"].enabled is True
    assert invoke(["jobs", "disable", "missing"]).exit_code == 1


def test_jobs_run_success_history_and_logs(invoke, app_paths, make_executable, tmp_path):
    write_jobs(app_paths, SIMPLE_JOB)
    _executable, args_file, env = make_fake_heybe(make_executable, tmp_path)
    result = invoke(["jobs", "run", "hello", "--json"], env=env)
    assert result.exit_code == 0
    payload = parse_json(result)["execution"]
    assert payload["status"] == "success"
    assert payload["exit_code"] == 0
    assert payload["skipped"] is False
    assert UTC_ISO_RE.match(payload["started_at"])
    assert UTC_ISO_RE.match(payload["ended_at"])
    assert payload["duration_seconds"] >= 0
    log_file = Path(payload["log_file"])
    assert log_file.exists()
    assert str(app_paths.logs_dir) in str(log_file)
    assert args_file.read_text().splitlines() == [
        "--no-input",
        "--no-color",
        "dev",
        "uuid",
    ]
    log_text = log_file.read_text(encoding="utf-8")
    assert "Status: success" in log_text
    assert "fake stdout" in log_text
    assert "fake stderr" in log_text
    assert "--no-input --no-color dev uuid" in log_text

    history = invoke(["jobs", "history", "--json"])
    assert history.exit_code == 0
    records = parse_json(history)["executions"]
    assert len(records) == 1
    assert records[0]["execution_id"] == payload["execution_id"]
    assert records[0]["job_name"] == "hello"
    assert records[0]["status"] == "success"
    assert records[0]["log_file"] == str(log_file)

    filtered = invoke(["jobs", "history", "--job", "hello", "--limit", "1", "--json"])
    assert len(parse_json(filtered)["executions"]) == 1
    other = invoke(["jobs", "history", "--job", "other", "--json"])
    assert parse_json(other)["executions"] == []
    assert invoke(["jobs", "history", "--limit", "0"]).exit_code == 2

    human_history = invoke(["jobs", "history"])
    assert "Job execution history" in human_history.stdout
    assert "hello" in human_history.stdout

    logs = invoke(["jobs", "logs", "hello", "--json"])
    assert logs.exit_code == 0
    logs_payload = parse_json(logs)
    assert logs_payload["execution_id"] == payload["execution_id"]
    assert "fake stdout" in logs_payload["content"]
    human_logs = invoke(["jobs", "logs", "hello"])
    assert human_logs.exit_code == 0
    assert "Status: success" in human_logs.stdout

    specific = invoke(["jobs", "logs", "hello", "--execution", payload["execution_id"], "--json"])
    assert specific.exit_code == 0
    assert parse_json(specific)["execution_id"] == payload["execution_id"]
    assert invoke(["jobs", "logs", "hello", "--execution", "nope"]).exit_code == 1
    assert invoke(["jobs", "logs", "missing"]).exit_code == 1


def test_jobs_run_human_stream_and_dry_run(invoke, app_paths, make_executable, tmp_path):
    write_jobs(app_paths, SIMPLE_JOB)
    _executable, args_file, env = make_fake_heybe(make_executable, tmp_path)
    human = invoke(["jobs", "run", "hello"], env=env)
    assert human.exit_code == 0
    assert "fake stdout" in human.stdout
    assert "fake stderr" in human.stderr
    assert "completed successfully" in human.stdout

    args_file.unlink()
    app_paths.history_db.unlink()
    dry = invoke(["jobs", "run", "hello", "--dry-run", "--json"], env=env)
    assert dry.exit_code == 0
    payload = parse_json(dry)["execution"]
    assert payload["dry_run"] is True
    assert payload["status"] == "dry_run"
    assert payload["command"][1:5] == ["--no-input", "--no-color", "dev", "uuid"]
    assert not args_file.exists()
    assert not app_paths.history_db.exists()
    human_dry = invoke(["jobs", "run", "hello", "--dry-run"], env=env)
    assert "Would run job 'hello'" in human_dry.stdout
    assert invoke(["jobs", "run", "missing"]).exit_code == 1


def test_jobs_run_failure_history_and_log(invoke, app_paths, make_executable, tmp_path):
    write_jobs(app_paths, SIMPLE_JOB)
    _executable, _args_file, env = make_fake_heybe(make_executable, tmp_path)
    result = invoke(
        ["jobs", "run", "hello", "--json"],
        env={**env, "FAKE_HEYBE_EXIT": "7"},
    )
    assert result.exit_code == 7
    payload = parse_json(result)["execution"]
    assert payload["status"] == "failed"
    assert payload["exit_code"] == 7
    assert "Process exited with code 7" in payload["error"]
    history_payload = parse_json(invoke(["jobs", "history", "--json"]))
    assert history_payload["executions"][0]["status"] == "failed"
    assert "Process exited with code 7" in history_payload["executions"][0]["error"]
    assert "Status: failed" in Path(payload["log_file"]).read_text(encoding="utf-8")


def test_jobs_run_timeout(invoke, app_paths, make_executable, tmp_path):
    write_jobs(app_paths, SIMPLE_JOB.replace("timeout = 5", "timeout = 1"))
    _executable, _args_file, env = make_fake_heybe(make_executable, tmp_path)
    started = time.monotonic()
    result = invoke(
        ["jobs", "run", "hello", "--json"],
        env={**env, "FAKE_HEYBE_SLEEP": "2"},
    )
    assert result.exit_code == 4
    assert time.monotonic() - started < 5
    payload = parse_json(result)["execution"]
    assert payload["status"] == "timeout"
    assert payload["exit_code"] == 124
    assert "Timed out after 1s" in payload["error"]
    history = parse_json(invoke(["jobs", "history", "--json"]))
    assert history["executions"][0]["status"] == "timeout"


def test_jobs_overlap_prevention_and_disable_option(invoke, app_paths, make_executable, tmp_path):
    write_jobs(app_paths, SIMPLE_JOB)
    _executable, args_file, env = make_fake_heybe(make_executable, tmp_path)
    lock_path = app_paths.locks_dir / "hello.lock"
    with job_lock(lock_path) as acquired:
        assert acquired is True
        skipped = invoke(["jobs", "run", "hello", "--json"], env=env)
    assert skipped.exit_code == 0
    payload = parse_json(skipped)["execution"]
    assert payload["status"] == "skipped"
    assert payload["skipped"] is True
    assert payload["exit_code"] is None
    assert payload["log_file"] is None
    assert "already running" in payload["error"]
    assert not args_file.exists()
    history = parse_json(invoke(["jobs", "history", "--json"]))
    assert history["executions"][0]["status"] == "skipped"

    after = invoke(["jobs", "run", "hello", "--json"], env=env)
    assert after.exit_code == 0
    assert parse_json(after)["execution"]["status"] == "success"

    write_jobs(app_paths, SIMPLE_JOB.replace("prevent_overlap = true", "prevent_overlap = false"))
    args_file.unlink()
    with job_lock(lock_path):
        allowed = invoke(["jobs", "run", "hello", "--json"], env=env)
    assert allowed.exit_code == 0
    assert parse_json(allowed)["execution"]["status"] == "success"
    assert args_file.exists()


def test_jobs_log_and_history_redact_sensitive_values(invoke, app_paths, make_executable, tmp_path):
    write_jobs(
        app_paths,
        """[jobs.secret]
command = ["notify", "discord", "hi", "--token", "supersecret"]
schedule = "0 9 * * *"
""",
    )
    _executable, _args_file, env = make_fake_heybe(make_executable, tmp_path)
    result = invoke(["jobs", "run", "secret", "--json"], env=env)
    assert result.exit_code == 0
    log_file = Path(parse_json(result)["execution"]["log_file"])
    log_text = log_file.read_text(encoding="utf-8")
    assert "supersecret" not in log_text
    assert "***" in log_text
    logs = invoke(["jobs", "logs", "secret", "--json"])
    assert "supersecret" not in logs.stdout
    assert "***" in parse_json(logs)["content"]
    show = invoke(["jobs", "show", "secret", "--json"])
    assert "supersecret" not in show.stdout


def test_jobs_history_retention_and_bounded_logs(invoke, app_paths, make_executable, tmp_path):
    write_jobs(app_paths, SIMPLE_JOB)
    _executable, _args_file, env = make_fake_heybe(make_executable, tmp_path)
    write_config(
        app_paths,
        "[jobs]\nhistory_max_entries = 2\nhistory_retention_days = 30\nlog_max_bytes = 256\n",
    )

    old_log = app_paths.logs_dir / "jobs" / "hello" / "old.log"
    old_log.parent.mkdir(parents=True, exist_ok=True)
    old_log.write_text("old log")
    store = HistoryStore(app_paths.history_db)
    store.add(
        ExecutionRecord(
            id="old-execution",
            job_name="hello",
            started_at="2020-01-01T00:00:00.000000Z",
            ended_at="2020-01-01T00:00:01.000000Z",
            duration_seconds=1.0,
            exit_code=0,
            status="success",
            error=None,
            log_file=str(old_log),
        )
    )

    for _ in range(3):
        result = invoke(["jobs", "run", "hello", "--json"], env=env)
        assert result.exit_code == 0

    history = parse_json(invoke(["jobs", "history", "--json"]))["executions"]
    assert len(history) == 2
    assert all(record["execution_id"] != "old-execution" for record in history)
    assert not old_log.exists()
    log_files = list((app_paths.logs_dir / "jobs" / "hello").glob("*.log"))
    assert len(log_files) == 2
    for log_file in log_files:
        assert log_file.stat().st_size <= 256


def test_truncate_utf8_limits_bytes():
    from heybe.modules.jobs.runner import truncate_utf8

    text = "a" * 1000
    truncated = truncate_utf8(text, 100)
    assert len(truncated.encode("utf-8")) <= 100
    assert truncated.endswith("[truncated]\n")
    short = "short text"
    assert truncate_utf8(short, 100) == short
    tiny = truncate_utf8("abcdef", 3)
    assert tiny == "abc"
    unicode_text = "é" * 100
    cut = truncate_utf8(unicode_text, 21)
    assert len(cut.encode("utf-8")) <= 21


def test_jobs_history_empty_when_no_database(invoke):
    result = invoke(["jobs", "history", "--json"])
    assert result.exit_code == 0
    assert parse_json(result)["executions"] == []
    human = invoke(["jobs", "history"])
    assert "No execution history" in human.stdout


def test_jobs_sync_cli_systemd_with_mocked_systemctl(invoke, app_paths, make_executable, tmp_path):
    write_jobs(
        app_paths,
        SIMPLE_JOB
        + """
[jobs.disabled]
command = ["system", "disk"]
schedule = "*/5 * * * *"
enabled = false
""",
    )
    fake_heybe, _args_file, _env = make_fake_heybe(make_executable, tmp_path)
    log = tmp_path / "systemctl.log"
    systemctl = make_executable(
        "systemctl",
        'printf "%s " "$@" >> "$FAKE_SYSTEMCTL_LOG"\necho >> "$FAKE_SYSTEMCTL_LOG"\nexit 0\n',
    )
    env = {
        "HEYBE_SCHEDULER_BACKEND": "systemd",
        "HEYBE_EXECUTABLE": str(fake_heybe),
        "FAKE_SYSTEMCTL_LOG": str(log),
        "PATH": f"{systemctl.parent}{os.pathsep}{os.environ.get('PATH', '')}",
    }

    dry = invoke(["jobs", "sync", "--dry-run", "--json"], env=env)
    assert dry.exit_code == 0
    dry_payload = parse_json(dry)
    assert dry_payload["backend"] == "systemd"
    assert dry_payload["dry_run"] is True
    assert dry_payload["changed"] is True
    assert {action["action"] for action in dry_payload["actions"]} == {"create"}
    assert {Path(action["path"]).name for action in dry_payload["actions"]} == {
        "heybe-job-hello.service",
        "heybe-job-hello.timer",
    }
    assert not app_paths.systemd_dir.exists()
    assert not log.exists()

    actual = invoke(["jobs", "sync", "--json"], env=env)
    assert actual.exit_code == 0
    payload = parse_json(actual)
    assert payload["changed"] is True
    service_path = app_paths.systemd_dir / "heybe-job-hello.service"
    timer_path = app_paths.systemd_dir / "heybe-job-hello.timer"
    assert service_path.exists() and timer_path.exists()
    assert not (app_paths.systemd_dir / "heybe-job-disabled.service").exists()
    assert str(fake_heybe.resolve()) in service_path.read_text(encoding="utf-8")
    assert "Persistent=true" in timer_path.read_text(encoding="utf-8")
    systemctl_calls = log.read_text(encoding="utf-8")
    assert "daemon-reload" in systemctl_calls
    assert "enable --now heybe-job-hello.timer" in systemctl_calls

    log_text = log.read_text(encoding="utf-8")
    second = invoke(["jobs", "sync", "--json"], env=env)
    assert second.exit_code == 0
    assert parse_json(second)["changed"] is False
    assert log.read_text(encoding="utf-8") == log_text

    assert invoke(["jobs", "disable", "hello"]).exit_code == 0
    removed = invoke(["jobs", "sync", "--json"], env=env)
    assert removed.exit_code == 0
    removed_payload = parse_json(removed)
    assert {action["action"] for action in removed_payload["actions"]} == {"remove"}
    assert not service_path.exists()
    assert not timer_path.exists()
    assert "disable --now heybe-job-hello.timer" in log.read_text(encoding="utf-8")
    human = invoke(["jobs", "sync"], env=env)
    assert human.exit_code == 0


def test_jobs_sync_cli_launchd_backend(invoke, app_paths, make_executable, tmp_path):
    write_jobs(app_paths, SIMPLE_JOB)
    fake_heybe, _args_file, _env = make_fake_heybe(make_executable, tmp_path)
    log = tmp_path / "launchctl.log"
    launchctl = make_executable(
        "launchctl",
        'printf "%s " "$@" >> "$FAKE_LAUNCHCTL_LOG"\necho >> "$FAKE_LAUNCHCTL_LOG"\nexit 0\n',
    )
    agents_dir = tmp_path / "LaunchAgents"
    env = {
        "HEYBE_SCHEDULER_BACKEND": "launchd",
        "HEYBE_LAUNCHD_AGENTS_DIR": str(agents_dir),
        "HEYBE_EXECUTABLE": str(fake_heybe),
        "FAKE_LAUNCHCTL_LOG": str(log),
        "PATH": f"{launchctl.parent}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    first = invoke(["jobs", "sync", "--json"], env=env)
    assert first.exit_code == 0
    payload = parse_json(first)
    assert payload["backend"] == "launchd"
    plist_path = agents_dir / "com.heybe.job.hello.plist"
    assert plist_path.exists()
    plist = plistlib.loads(plist_path.read_bytes())
    assert plist["Label"] == "com.heybe.job.hello"
    assert plist["ProgramArguments"][0] == str(fake_heybe.resolve())
    assert "bootstrap" in log.read_text(encoding="utf-8")

    second = invoke(["jobs", "sync", "--json"], env=env)
    assert second.exit_code == 0
    assert parse_json(second)["changed"] is False

    bad_backend = invoke(
        ["jobs", "sync", "--json"],
        env={**env, "HEYBE_SCHEDULER_BACKEND": "unknown"},
    )
    assert bad_backend.exit_code == 2
    assert "HEYBE_SCHEDULER_BACKEND" in bad_backend.stderr
