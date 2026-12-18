"""Rich-based console output with JSON and non-interactive modes."""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from heybe.core.errors import HeybeError


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def json_text(payload: Any) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False, default=_json_default)


class ProgressReporter:
    """Minimal progress API used by batch and long-running commands."""

    def advance(self, amount: int = 1, *, description: str | None = None) -> None:
        raise NotImplementedError

    def set_description(self, description: str) -> None:
        raise NotImplementedError

    def set_total(self, total: int) -> None:
        raise NotImplementedError


class _NullProgress(ProgressReporter):
    def advance(self, amount: int = 1, *, description: str | None = None) -> None:
        return None

    def set_description(self, description: str) -> None:
        return None

    def set_total(self, total: int) -> None:
        return None


class _RichProgress(ProgressReporter):
    def __init__(self, progress: Any, task_id: Any) -> None:
        self._progress = progress
        self._task_id = task_id

    def advance(self, amount: int = 1, *, description: str | None = None) -> None:
        if description is not None:
            self._progress.update(self._task_id, advance=amount, description=description)
        else:
            self._progress.update(self._task_id, advance=amount)

    def set_description(self, description: str) -> None:
        self._progress.update(self._task_id, description=description)

    def set_total(self, total: int) -> None:
        self._progress.update(self._task_id, total=max(0, total))


class Output:
    """Consistent stdout/stderr rendering for human and JSON output."""

    def __init__(
        self,
        *,
        json_output: bool = False,
        no_color: bool = False,
        quiet: bool = False,
        verbose: bool = False,
        dry_run: bool = False,
        no_input: bool = False,
    ) -> None:
        self.json_output = json_output
        self.no_color = no_color
        self.quiet = quiet
        self.verbose = verbose
        self.dry_run = dry_run
        self.no_input = no_input
        self._stdout_console: Any = None
        self._stderr_console: Any = None
        self._stream_lock = threading.Lock()

    def configure(
        self,
        *,
        json_output: bool | None = None,
        no_color: bool | None = None,
        quiet: bool | None = None,
        verbose: bool | None = None,
        dry_run: bool | None = None,
        no_input: bool | None = None,
    ) -> None:
        updated = False
        for name, value in (
            ("json_output", json_output),
            ("no_color", no_color),
            ("quiet", quiet),
            ("verbose", verbose),
            ("dry_run", dry_run),
            ("no_input", no_input),
        ):
            if value is not None and getattr(self, name) != value:
                setattr(self, name, value)
                updated = True
        if updated:
            self._stdout_console = None
            self._stderr_console = None

    @property
    def stdout_console(self) -> Any:
        if self._stdout_console is None:
            from rich.console import Console

            disable_color = self.no_color or self.json_output
            self._stdout_console = Console(
                file=sys.stdout,
                no_color=disable_color,
                color_system=None if disable_color else "auto",
                force_terminal=False if disable_color else None,
                highlight=False,
                emoji=False,
                markup=True,
                soft_wrap=False,
            )
        return self._stdout_console

    @property
    def stderr_console(self) -> Any:
        if self._stderr_console is None:
            from rich.console import Console

            disable_color = self.no_color or self.json_output
            self._stderr_console = Console(
                file=sys.stderr,
                no_color=disable_color,
                color_system=None if disable_color else "auto",
                force_terminal=False if disable_color else None,
                highlight=False,
                emoji=False,
                markup=True,
                soft_wrap=False,
            )
        return self._stderr_console

    def render(self, renderable: Any, *, markup: bool = True) -> None:
        """Print a human-readable result to stdout."""

        if self.json_output:
            return
        self.stdout_console.print(renderable, markup=markup)

    def line(self, text: str) -> None:
        """Print a raw single value line (secrets, UUIDs, checksums, paths)."""

        if self.json_output:
            return
        self.stdout_console.print(text, markup=False, highlight=False, soft_wrap=True)

    def raw_stdout(self, text: str, *, allow_json: bool = False) -> None:
        if self.json_output and not allow_json:
            return
        with self._stream_lock:
            sys.stdout.write(text)
            if text and not text.endswith("\n"):
                sys.stdout.write("\n")
            sys.stdout.flush()

    def raw_stderr(self, text: str) -> None:
        with self._stream_lock:
            sys.stderr.write(text)
            if text and not text.endswith("\n"):
                sys.stderr.write("\n")
            sys.stderr.flush()

    def emit_json(self, payload: Any) -> None:
        """Emit machine-readable JSON to stdout."""

        sys.stdout.write(json_text(payload) + "\n")
        sys.stdout.flush()

    def success(self, message: str) -> None:
        if self.json_output or self.quiet:
            return
        from rich.text import Text

        self.stdout_console.print(Text.assemble(("✓ ", "green"), message))

    def info(self, message: str) -> None:
        if self.json_output or self.quiet:
            return
        self.stderr_console.print(message, markup=False, highlight=False)

    def debug(self, message: str) -> None:
        if not self.verbose:
            return
        if self.json_output:
            sys.stderr.write(f"debug: {message}\n")
            sys.stderr.flush()
        else:
            self.stderr_console.print(f"[dim]debug:[/dim] {message}", highlight=False)

    def warning(self, message: str) -> None:
        from rich.text import Text

        if self.json_output:
            sys.stderr.write(f"warning: {message}\n")
            sys.stderr.flush()
            return
        self.stderr_console.print(Text.assemble(("Warning: ", "yellow"), message))

    def error(self, message: str, *, hint: str | None = None) -> None:
        if self.json_output:
            payload: dict[str, Any] = {"error": {"message": message}}
            if hint:
                payload["error"]["hint"] = hint
            sys.stderr.write(json_text(payload) + "\n")
            sys.stderr.flush()
            return
        from rich.text import Text

        self.stderr_console.print(Text.assemble(("Error: ", "bold red"), message))
        if hint:
            self.stderr_console.print(Text(f"Hint: {hint}", style="dim"))

    def error_from_exception(self, exc: HeybeError) -> None:
        self.error(exc.message, hint=exc.hint)

    @contextmanager
    def progress(
        self,
        description: str,
        *,
        total: int | None,
        transient: bool = False,
        unit: str = "items",
    ) -> Generator[ProgressReporter]:
        if self.json_output or self.quiet or self.dry_run or (total is not None and total <= 0):
            yield _NullProgress()
            return
        if unit not in {"items", "bytes"}:
            raise ValueError(f"Unsupported progress unit: {unit}")
        console = self.stderr_console
        if not console.is_terminal:
            yield _NullProgress()
            return
        from rich.progress import (
            BarColumn,
            DownloadColumn,
            MofNCompleteColumn,
            Progress,
            TextColumn,
            TimeElapsedColumn,
            TransferSpeedColumn,
        )

        columns: list[Any] = [
            TextColumn("{task.description}", markup=False),
            BarColumn(),
        ]
        if unit == "bytes":
            columns.append(DownloadColumn(binary_units=True))
            columns.append(TransferSpeedColumn())
        else:
            columns.append(MofNCompleteColumn())
        columns.append(TimeElapsedColumn())
        try:
            stdout_tty = bool(sys.stdout.isatty())
        except (AttributeError, OSError, ValueError):
            stdout_tty = False
        with Progress(
            *columns,
            console=console,
            transient=transient,
            redirect_stdout=stdout_tty,
            redirect_stderr=True,
        ) as progress:
            task_id = progress.add_task(description, total=total)
            yield _RichProgress(progress, task_id)


def is_interactive_terminal() -> bool:
    """Return True when both stdin and stdout are attached to a TTY."""

    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except (AttributeError, ValueError, OSError):
        return False
