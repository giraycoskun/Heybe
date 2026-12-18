"""Tests for the shared process execution service."""

from __future__ import annotations

import os
import sys
import threading
import time

import pytest

from heybe.core.errors import (
    CommandTimeoutError,
    DependencyMissingError,
    ExternalCommandError,
    NotFoundError,
    ProcessCancelledError,
    UsageError,
)
from heybe.core.process import ProcessRunner, run_bounded_batch

PYTHON = sys.executable


def test_find_and_resolve_uses_path_and_overrides(tmp_path):
    executable = tmp_path / "custom-tool"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    runner = ProcessRunner(base_env={"PATH": str(tmp_path)})
    assert runner.find("custom-tool") == str(executable)
    assert runner.find("custom-tool", override=str(executable)) == str(executable)
    assert runner.resolve("custom-tool") == str(executable)
    with pytest.raises(DependencyMissingError) as exc_info:
        runner.resolve("missing-tool")
    assert exc_info.value.exit_code == 3
    assert "missing-tool" in exc_info.value.message


def test_run_captures_output_with_spaces_and_special_characters(tmp_path):
    runner = ProcessRunner()
    args = ["a b", "$HOME; rm -rf /", "semi;colon", 'quote"inside', "ümlaut"]
    code = "import json, os, sys; print(json.dumps(sys.argv[1:])); print(os.getcwd()); print(os.environ.get('HEYBE_TEST_ENV'))"
    result = runner.run(
        [PYTHON, "-c", code, *args],
        cwd=tmp_path,
        env={"HEYBE_TEST_ENV": "from-override"},
        capture=True,
    )
    lines = result.stdout.splitlines()
    import json

    assert json.loads(lines[0]) == args
    assert lines[1] == str(tmp_path)
    assert lines[2] == "from-override"
    assert result.returncode == 0
    assert result.ok
    assert result.dry_run is False
    assert result.redacted_command[0] == PYTHON


def test_run_supports_stdin_text():
    runner = ProcessRunner()
    result = runner.run(
        [PYTHON, "-c", "import sys; print(sys.stdin.read().upper())"],
        stdin_text="hello from stdin",
    )
    assert result.stdout.strip() == "HELLO FROM STDIN"


def test_run_streams_output_callbacks_and_captures():
    runner = ProcessRunner()
    events: list[tuple[str, str]] = []
    code = "import sys; print('out-line'); print('err-line', file=sys.stderr)"
    result = runner.run(
        [PYTHON, "-c", code],
        on_output=lambda stream, line: events.append((stream, line)),
    )
    assert ("stdout", "out-line\n") in events
    assert ("stderr", "err-line\n") in events
    assert "out-line" in result.stdout
    assert "err-line" in result.stderr


def test_run_nonzero_exit_capture_and_check_failure():
    runner = ProcessRunner()
    code = "import sys; print('oops', file=sys.stderr); sys.exit(7)"
    uncheck = runner.run(
        [PYTHON, "-c", code, "--token", "supersecret"],
        check=False,
    )
    assert uncheck.returncode == 7
    assert not uncheck.ok
    assert "oops" in uncheck.stderr

    with pytest.raises(ExternalCommandError) as exc_info:
        runner.run([PYTHON, "-c", code, "--token", "supersecret"])
    message = exc_info.value.message
    assert "exit code 7" in message
    assert "supersecret" not in message
    assert "--token" in message
    assert "***" in message
    assert "oops" in message


def test_run_failure_redacts_secret_echoed_in_output():
    runner = ProcessRunner()
    code = "import sys; print('failed with', sys.argv[1], file=sys.stderr); sys.exit(2)"
    with pytest.raises(ExternalCommandError) as exc_info:
        runner.run([PYTHON, "-c", code, "--password", "verysecretvalue"])
    assert "verysecretvalue" not in exc_info.value.message
    assert "***" in exc_info.value.message


def test_run_timeout_with_check_and_without_check():
    runner = ProcessRunner()
    start = time.monotonic()
    with pytest.raises(CommandTimeoutError) as exc_info:
        runner.run([PYTHON, "-c", "import time; time.sleep(5)"], timeout=0.15)
    assert exc_info.value.exit_code == 4
    assert "timed out" in exc_info.value.message.lower()
    assert time.monotonic() - start < 4

    result = runner.run(
        [PYTHON, "-c", "import time; time.sleep(5)"],
        timeout=0.15,
        check=False,
    )
    assert result.timed_out is True
    assert result.returncode != 0
    assert time.monotonic() - start < 8


def test_run_cancellation_event():
    runner = ProcessRunner()
    cancel = threading.Event()

    def _cancel_soon():
        time.sleep(0.1)
        cancel.set()

    thread = threading.Thread(target=_cancel_soon)
    thread.start()
    started = time.monotonic()
    result = runner.run(
        [PYTHON, "-c", "import time; time.sleep(5)"],
        cancel_event=cancel,
        check=False,
    )
    thread.join()
    assert result.cancelled is True
    assert time.monotonic() - started < 4

    cancel2 = threading.Event()

    def _cancel_soon2():
        time.sleep(0.1)
        cancel2.set()

    thread2 = threading.Thread(target=_cancel_soon2)
    thread2.start()
    with pytest.raises(ProcessCancelledError):
        runner.run(
            [PYTHON, "-c", "import time; time.sleep(5)"],
            cancel_event=cancel2,
            check=True,
        )
    thread2.join()


def test_run_keyboard_interrupt_terminates_child(tmp_path, monkeypatch):
    runner = ProcessRunner()
    pid_file = tmp_path / "child.pid"
    code = (
        "import os, pathlib, sys, time; "
        "pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); "
        "time.sleep(30)"
    )
    real_sleep = time.sleep

    def interrupt_after_start(seconds: float) -> None:
        real_sleep(0.25)
        raise KeyboardInterrupt

    monkeypatch.setattr("heybe.core.process.time.sleep", interrupt_after_start)
    started = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        runner.run([PYTHON, "-c", code, str(pid_file)])
    assert time.monotonic() - started < 4
    assert pid_file.exists()
    child_pid = int(pid_file.read_text())
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            break
        real_sleep(0.05)
    else:
        os.kill(child_pid, 9)
        pytest.fail("Child process was not terminated on KeyboardInterrupt")


def test_run_dry_run_does_not_spawn_process(tmp_path):
    marker = tmp_path / "marker"
    runner = ProcessRunner()
    result = runner.run(
        [PYTHON, "-c", f"import pathlib; pathlib.Path({str(marker)!r}).write_text('x')"],
        dry_run=True,
        check=True,
    )
    assert result.dry_run is True
    assert result.returncode == 0
    assert not marker.exists()

    missing = runner.run(["definitely-missing-binary", "--token", "abc"], dry_run=True)
    assert missing.dry_run is True
    assert missing.command == ("definitely-missing-binary", "--token", "abc")


def test_run_validation_errors(tmp_path):
    runner = ProcessRunner()
    with pytest.raises(UsageError):
        runner.run([])
    with pytest.raises(UsageError):
        runner.run([PYTHON, "-c", "pass"], timeout=0)
    with pytest.raises(UsageError):
        runner.run([PYTHON, "bad\x00arg"])
    with pytest.raises(NotFoundError):
        runner.run([PYTHON, "-c", "pass"], cwd=tmp_path / "missing")
    with pytest.raises(DependencyMissingError):
        runner.run(["missing-executable-xyz"])
    with pytest.raises(ValueError):
        runner.run([PYTHON, "-c", "pass"], capture=True, inherit_stdio=True)


def test_run_capture_false_and_inherit_stdio():
    runner = ProcessRunner()
    result = runner.run([PYTHON, "-c", "import sys; sys.exit(0)"], capture=False)
    assert result.returncode == 0
    inherited = runner.run([PYTHON, "-c", "pass"], capture=False, inherit_stdio=True)
    assert inherited.returncode == 0


def test_run_bounded_batch_preserves_order_and_limits_concurrency():
    active = 0
    peak = 0
    lock = threading.Lock()

    def worker(item: int) -> int:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        if item == 3:
            raise ValueError("boom")
        return item * 2

    completed: list[int] = []
    outcomes = run_bounded_batch(
        list(range(6)),
        worker,
        max_workers=2,
        on_complete=lambda outcome: completed.append(outcome.index),
    )
    assert peak <= 2
    assert len(outcomes) == 6
    assert sorted(outcome.index for outcome in outcomes) == list(range(6))
    assert sorted(completed) == list(range(6))
    for index, outcome in enumerate(outcomes):
        assert outcome.item == index
        if index == 3:
            assert outcome.ok is False
            assert isinstance(outcome.error, ValueError)
        else:
            assert outcome.ok is True
            assert outcome.value == index * 2
    assert run_bounded_batch([], lambda item: item) == []
    with pytest.raises(ValueError):
        run_bounded_batch([1], lambda item: item, max_workers=0)
