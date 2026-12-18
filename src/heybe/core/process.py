"""Shared, shell-free external process execution service."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from heybe.core.errors import (
    CommandTimeoutError,
    DependencyMissingError,
    ExternalCommandError,
    NotFoundError,
    ProcessCancelledError,
    UsageError,
)
from heybe.core.redaction import (
    format_command,
    redact_args,
    redact_text,
    sensitive_argument_values,
)


@dataclass(frozen=True)
class ProcessResult:
    """Structured outcome of a process invocation."""

    command: tuple[str, ...]
    resolved_executable: str
    returncode: int
    stdout: str
    stderr: str
    duration_seconds: float
    dry_run: bool = False
    timed_out: bool = False
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.cancelled

    @property
    def redacted_command(self) -> tuple[str, ...]:
        return tuple(redact_args(self.command))

    @property
    def display_command(self) -> str:
        return format_command(self.command)


@dataclass(frozen=True)
class BatchOutcome[T, R]:
    """Outcome for one item in a bounded concurrent batch."""

    item: T
    index: int
    value: R | None = None
    error: Exception | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


class ProcessRunner:
    """Run local executables without invoking a shell."""

    def __init__(
        self,
        *,
        base_env: Mapping[str, str] | None = None,
        which: Callable[..., str | None] | None = None,
    ) -> None:
        self._base_env = dict(os.environ if base_env is None else base_env)
        self._which = which or shutil.which

    def _merged_env(self, overrides: Mapping[str, str] | None = None) -> dict[str, str]:
        merged = dict(self._base_env)
        if overrides:
            for key, value in overrides.items():
                merged[str(key)] = str(value)
        return merged

    def find(
        self,
        executable: str,
        *,
        override: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> str | None:
        """Locate an executable via PATH or an explicit configured override."""

        candidate = (override or "").strip() or executable.strip()
        if not candidate:
            return None
        path = Path(candidate).expanduser()
        if path.is_absolute() or os.sep in candidate or (os.altsep and os.altsep in candidate):
            if path.is_file() and os.access(path, os.X_OK):
                return str(path.resolve())
            return None
        merged = self._merged_env(env)
        search_path = merged.get("PATH")
        try:
            try:
                found = self._which(candidate, path=search_path)
            except TypeError:
                found = self._which(candidate)
        except OSError:
            return None
        return found if found and Path(found).is_file() else None

    def resolve(
        self,
        executable: str,
        *,
        override: str | None = None,
        env: Mapping[str, str] | None = None,
        hint: str | None = None,
    ) -> str:
        found = self.find(executable, override=override, env=env)
        if found is None:
            raise DependencyMissingError(
                f"Required executable '{executable}' was not found.",
                hint=hint or "Install it or add it to PATH (or configure its path in config.toml).",
            )
        return found

    def run(
        self,
        command: Sequence[str],
        *,
        cwd: Path | str | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
        stdin_text: str | None = None,
        capture: bool = True,
        inherit_stdio: bool = False,
        dry_run: bool = False,
        check: bool = True,
        cancel_event: threading.Event | None = None,
        on_output: Callable[[str, str], None] | None = None,
    ) -> ProcessResult:
        """Execute a command with shell=False and return a structured result."""

        command_list = [str(part) for part in command]
        if not command_list or not command_list[0]:
            raise UsageError("Command must not be empty.")
        if any("\x00" in argument for argument in command_list):
            raise UsageError("Command arguments cannot contain null bytes.")
        if timeout is not None and timeout <= 0:
            raise UsageError("Timeout must be greater than zero.")
        if inherit_stdio and capture:
            raise ValueError("inherit_stdio and capture cannot both be enabled")

        merged_env = self._merged_env(env)
        found = self.find(command_list[0], env=env)
        if dry_run:
            return ProcessResult(
                command=tuple(command_list),
                resolved_executable=found or command_list[0],
                returncode=0,
                stdout="",
                stderr="",
                duration_seconds=0.0,
                dry_run=True,
            )
        if found is None:
            raise DependencyMissingError(
                f"Required executable '{command_list[0]}' was not found.",
                hint="Install it or add it to PATH (or configure its path in config.toml).",
            )
        argv = [found, *command_list[1:]]

        cwd_path: Path | None = None
        if cwd is not None:
            cwd_path = Path(cwd).expanduser()
            if not cwd_path.is_dir():
                raise NotFoundError(f"Working directory does not exist: {cwd_path}")

        started = time.monotonic()
        try:
            if inherit_stdio:
                process = subprocess.Popen(
                    argv,
                    cwd=cwd_path,
                    env=merged_env,
                    stdin=None,
                    stdout=None,
                    stderr=None,
                    shell=False,
                    text=True,
                    start_new_session=True,
                )
            elif capture:
                process = subprocess.Popen(
                    argv,
                    cwd=cwd_path,
                    env=merged_env,
                    stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    shell=False,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    start_new_session=True,
                )
            else:
                process = subprocess.Popen(
                    argv,
                    cwd=cwd_path,
                    env=merged_env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    text=True,
                    start_new_session=True,
                )
        except OSError as exc:
            secrets = sensitive_argument_values(command_list)
            detail = redact_text(str(exc), extra_secrets=secrets)
            raise ExternalCommandError(
                f"Failed to start command: {format_command(command_list)}\n{detail}",
                returncode=None,
            ) from exc

        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []
        readers: list[threading.Thread] = []
        writer: threading.Thread | None = None
        output_lock = threading.Lock()

        if capture:
            assert process.stdout is not None
            assert process.stderr is not None

            def _read_stream(stream: Any, chunks: list[str], stream_name: str) -> None:
                text_stream: Any = stream
                try:
                    for line in iter(text_stream.readline, ""):
                        chunks.append(line)
                        if on_output is not None:
                            with output_lock, suppress(Exception):
                                on_output(stream_name, line)
                finally:
                    with suppress(Exception):
                        text_stream.close()

            for stream, chunks, stream_name in (
                (process.stdout, stdout_chunks, "stdout"),
                (process.stderr, stderr_chunks, "stderr"),
            ):
                thread = threading.Thread(
                    target=_read_stream,
                    args=(stream, chunks, stream_name),
                    daemon=True,
                )
                thread.start()
                readers.append(thread)

        stdin_stream = process.stdin
        if stdin_text is not None and capture and stdin_stream is not None:

            def _write_stdin() -> None:
                assert stdin_stream is not None
                try:
                    stdin_stream.write(stdin_text)
                    stdin_stream.flush()
                except (BrokenPipeError, OSError, ValueError):
                    pass
                finally:
                    with suppress(Exception):
                        stdin_stream.close()

            writer = threading.Thread(target=_write_stdin, daemon=True)
            writer.start()

        timed_out = False
        cancelled = False
        deadline = started + timeout if timeout is not None else None
        try:
            while True:
                returncode = process.poll()
                if returncode is not None:
                    break
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                    break
                time.sleep(0.02)
        except KeyboardInterrupt:
            _terminate_process(process)
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=2)
            for thread in readers:
                thread.join(timeout=2)
            if writer is not None:
                writer.join(timeout=1)
            raise

        if timed_out or cancelled:
            _terminate_process(process)
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=2)
        else:
            with suppress(Exception):
                process.wait()

        for thread in readers:
            thread.join(timeout=5)
        if writer is not None:
            writer.join(timeout=2)

        duration = time.monotonic() - started
        returncode = process.returncode if process.returncode is not None else -9
        result = ProcessResult(
            command=tuple(command_list),
            resolved_executable=found,
            returncode=returncode,
            stdout="".join(stdout_chunks),
            stderr="".join(stderr_chunks),
            duration_seconds=duration,
            dry_run=False,
            timed_out=timed_out,
            cancelled=cancelled,
        )

        if cancelled:
            if check:
                raise ProcessCancelledError(
                    f"Command was cancelled: {format_command(command_list)}"
                )
            return result
        if timed_out:
            if check:
                raise CommandTimeoutError(
                    f"Command timed out after {timeout}s: {format_command(command_list)}",
                    timeout=timeout,
                    partial_stdout=result.stdout,
                    partial_stderr=result.stderr,
                )
            return result
        if check and returncode != 0:
            secrets = sensitive_argument_values(command_list)
            detail_source = result.stderr.strip() or result.stdout.strip()
            detail = ""
            if detail_source:
                last_line = detail_source.splitlines()[-1][:500]
                detail = redact_text(last_line, extra_secrets=secrets)
            message = f"Command failed with exit code {returncode}: {format_command(command_list)}"
            if detail:
                message = f"{message}\n{detail}"
            raise ExternalCommandError(message, returncode=returncode)
        return result


def _terminate_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError, AttributeError):
        with suppress(OSError):
            process.terminate()
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError, AttributeError):
            with suppress(OSError):
                process.kill()
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=2)


BATCH_CONCURRENCY_MIN = 1
BATCH_CONCURRENCY_MAX = 32


def validate_concurrency(value: int) -> int:
    """Validate a bounded worker count shared by parallel batch operations."""

    if value < BATCH_CONCURRENCY_MIN or value > BATCH_CONCURRENCY_MAX:
        raise UsageError(
            f"Concurrency must be between {BATCH_CONCURRENCY_MIN} and {BATCH_CONCURRENCY_MAX}."
        )
    return value


def run_bounded_batch[T, R](
    items: Sequence[T],
    worker: Callable[[T], R],
    *,
    max_workers: int = 2,
    cancel_event: threading.Event | None = None,
    on_complete: Callable[[BatchOutcome[T, R]], None] | None = None,
) -> list[BatchOutcome[T, R]]:
    """Run ``worker`` over items with bounded concurrency, preserving order."""

    if max_workers < BATCH_CONCURRENCY_MIN:
        raise ValueError("max_workers must be at least 1")
    if not items:
        return []
    cancel = cancel_event or threading.Event()
    outcomes: list[BatchOutcome[T, R] | None] = [None] * len(items)
    executor = ThreadPoolExecutor(max_workers=min(max_workers, len(items)))
    futures = {executor.submit(worker, item): index for index, item in enumerate(items)}
    try:
        for future in as_completed(futures):
            index = futures[future]
            item = items[index]
            try:
                value = future.result()
            except Exception as exc:
                outcome: BatchOutcome[T, R] = BatchOutcome(item=item, index=index, error=exc)
            else:
                outcome = BatchOutcome(item=item, index=index, value=value)
            outcomes[index] = outcome
            if on_complete is not None:
                on_complete(outcome)
    except KeyboardInterrupt:
        cancel.set()
        for future in futures:
            future.cancel()
        executor.shutdown(wait=False, cancel_futures=True)
        raise
    else:
        executor.shutdown(wait=True)

    return [outcome for outcome in outcomes if outcome is not None]
