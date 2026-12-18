"""Error types and exit codes shared across Heybe."""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    """Process exit codes used by Heybe."""

    OK = 0
    ERROR = 1
    USAGE = 2
    DEPENDENCY_MISSING = 3
    TIMEOUT = 4
    INTERRUPTED = 130


class HeybeError(Exception):
    """Base class for expected, user-facing failures."""

    exit_code: int = ExitCode.ERROR

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class UsageError(HeybeError):
    """Invalid command usage or input."""

    exit_code = ExitCode.USAGE


class ConfigurationError(UsageError):
    """Missing or invalid configuration or credentials."""


class NotFoundError(HeybeError):
    """A requested resource, job, script, or file does not exist."""


class DependencyMissingError(HeybeError):
    """An optional external tool is required but not installed."""

    exit_code = ExitCode.DEPENDENCY_MISSING


class NotificationError(HeybeError):
    """A notification provider could not deliver the message."""


class ExternalCommandError(HeybeError):
    """An external command exited with a non-zero status."""

    def __init__(
        self,
        message: str,
        *,
        returncode: int | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message, hint=hint)
        self.returncode = returncode


class CommandTimeoutError(HeybeError):
    """An external command exceeded its timeout."""

    exit_code = ExitCode.TIMEOUT

    def __init__(
        self,
        message: str,
        *,
        timeout: float | None = None,
        partial_stdout: str = "",
        partial_stderr: str = "",
    ) -> None:
        super().__init__(
            message, hint="Increase the timeout or run the tool directly to inspect it."
        )
        self.timeout = timeout
        self.partial_stdout = partial_stdout
        self.partial_stderr = partial_stderr


class ProcessCancelledError(HeybeError):
    """An external command was cancelled."""

    exit_code = ExitCode.INTERRUPTED
