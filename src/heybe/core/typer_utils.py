"""Shared Typer helpers for command registration, global options, and errors."""

from __future__ import annotations

import functools
import inspect
import time
import traceback
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Annotated, Any, cast

import typer

from heybe.core.errors import ExitCode, HeybeError
from heybe.core.process import ProcessRunner
from heybe.core.redaction import redact_text
from heybe.core.runtime import Runtime, get_runtime

_GLOBAL_EXTRA_NAMES = (
    "global_json_output",
    "global_verbose",
    "global_quiet",
    "global_no_color",
    "global_no_input",
    "global_dry_run",
    "global_config_path",
)


def _global_extra_parameters() -> list[inspect.Parameter]:
    return [
        inspect.Parameter(
            "global_json_output",
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Annotated[
                bool | None,
                typer.Option(
                    "--json", is_flag=True, hidden=True, help="Emit machine-readable JSON."
                ),
            ],
        ),
        inspect.Parameter(
            "global_verbose",
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Annotated[
                bool | None,
                typer.Option(
                    "--verbose", "-v", is_flag=True, hidden=True, help="Verbose diagnostics."
                ),
            ],
        ),
        inspect.Parameter(
            "global_quiet",
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Annotated[
                bool | None,
                typer.Option(
                    "--quiet",
                    "-q",
                    is_flag=True,
                    hidden=True,
                    help="Suppress informational output.",
                ),
            ],
        ),
        inspect.Parameter(
            "global_no_color",
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Annotated[
                bool | None,
                typer.Option(
                    "--no-color", is_flag=True, hidden=True, help="Disable colored output."
                ),
            ],
        ),
        inspect.Parameter(
            "global_no_input",
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Annotated[
                bool | None,
                typer.Option(
                    "--no-input", is_flag=True, hidden=True, help="Never prompt for input."
                ),
            ],
        ),
        inspect.Parameter(
            "global_dry_run",
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Annotated[
                bool | None,
                typer.Option(
                    "--dry-run", is_flag=True, hidden=True, help="Show what would happen."
                ),
            ],
        ),
        inspect.Parameter(
            "global_config_path",
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Annotated[
                str | None,
                typer.Option(
                    "--config", metavar="PATH", hidden=True, help="Configuration file path."
                ),
            ],
        ),
    ]


def with_global_options(func: Callable[..., Any]) -> Callable[..., Any]:
    """Allow global flags after a command name by attaching hidden options."""

    signature = inspect.signature(func)
    existing = set(signature.parameters)
    if "ctx" not in existing:
        name = getattr(func, "__name__", repr(func))
        raise TypeError(f"Command {name!r} must accept a first 'ctx: typer.Context' parameter.")
    extras = [param for param in _global_extra_parameters() if param.name not in existing]
    new_signature = signature.replace(parameters=[*signature.parameters.values(), *extras])
    ctx_position = list(signature.parameters).index("ctx")

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        ctx = kwargs.get("ctx")
        if ctx is None and len(args) > ctx_position:
            ctx = args[ctx_position]
        values = {param.name: kwargs.pop(param.name, None) for param in extras}
        runtime = get_runtime(ctx) if ctx is not None else None
        if runtime is not None:
            runtime.apply_global_options(
                json_output=values["global_json_output"],
                verbose=values["global_verbose"],
                quiet=values["global_quiet"],
                no_color=values["global_no_color"],
                no_input=values["global_no_input"],
                dry_run=values["global_dry_run"],
                config_path=values["global_config_path"],
            )
        return func(*args, **kwargs)

    cast(Any, wrapper).__signature__ = new_signature
    wrapper.__annotations__ = dict(getattr(func, "__annotations__", {}))
    return wrapper


class HeybeTyper(typer.Typer):
    """Typer app that automatically supports global flags on every command."""

    def command(self, *args: Any, **kwargs: Any) -> Callable[[Callable[..., Any]], Any]:
        register = super().command(*args, **kwargs)

        def decorator(func: Callable[..., Any]) -> Any:
            return register(with_global_options(func))

        return decorator


def new_group(name: str, help_text: str) -> HeybeTyper:
    """Create a built-in command group with shared global option support."""

    group = HeybeTyper(
        name=name,
        help=help_text,
        add_completion=False,
        invoke_without_command=True,
        rich_markup_mode="rich",
        pretty_exceptions_enable=False,
        context_settings={"help_option_names": ["-h", "--help"]},
    )

    @group.callback()
    @with_global_options
    def _group_callback(ctx: typer.Context) -> None:
        if ctx.invoked_subcommand is None:
            typer.echo(ctx.get_help())
            raise typer.Exit(0)

    return group


def runtime_from_context(ctx: typer.Context) -> Runtime:
    runtime = get_runtime(ctx)
    if runtime is None:
        raise RuntimeError("Heybe runtime context was not initialized.")
    return runtime


@contextmanager
def task_notification(runtime: Runtime, *, enabled: bool, task: str) -> Generator[None]:
    """Send an ntfy completion notification after a long-running command."""

    if not enabled or runtime.dry_run:
        yield
        return

    from heybe.modules.notify.service import (
        prepare_task_notification,
        send_task_completion_notification,
    )

    try:
        prepared = prepare_task_notification(runtime.config.notify)
    except HeybeError as exc:
        runtime.output.error(exc.message, hint=exc.hint)
        raise typer.Exit(int(exc.exit_code)) from None

    started = time.monotonic()
    exit_code = 0
    try:
        yield
    except typer.Exit as exc:
        exit_code = exc.exit_code if isinstance(exc.exit_code, int) else 1
        raise
    except KeyboardInterrupt:
        exit_code = 130
        raise
    except BaseException:
        exit_code = 1
        raise
    finally:
        duration = max(0.0, time.monotonic() - started)
        try:
            send_task_completion_notification(
                prepared,
                task=task,
                exit_code=exit_code,
                duration_seconds=duration,
            )
        except HeybeError as exc:
            runtime.output.warning(f"Completion notification failed: {exc.message}")
        except Exception as exc:
            runtime.output.warning(f"Completion notification failed: {redact_text(str(exc))}")


def execute_action[T](runtime: Runtime, action: Callable[[], T]) -> T:
    """Run business logic, converting expected failures into clean exit codes."""

    try:
        return action()
    except (typer.Exit, SystemExit):
        raise
    except KeyboardInterrupt:
        runtime.output.error("Cancelled.")
        raise typer.Exit(int(ExitCode.INTERRUPTED)) from None
    except HeybeError as exc:
        runtime.output.error(exc.message, hint=exc.hint)
        raise typer.Exit(int(exc.exit_code)) from None
    except OSError as exc:
        runtime.output.error(redact_text(str(exc)))
        raise typer.Exit(int(ExitCode.ERROR)) from None
    except Exception as exc:
        runtime.output.error(redact_text(f"Unexpected error: {exc}"))
        if runtime.verbose:
            runtime.output.debug(redact_text(traceback.format_exc()))
        raise typer.Exit(int(ExitCode.ERROR)) from None


def run_process_action(runtime: Runtime, command: list[str], *, check: bool = True) -> Any:
    """Convenience helper kept small for module CLI handlers."""

    return ProcessRunner(base_env=runtime.env).run(command, dry_run=runtime.dry_run, check=check)
