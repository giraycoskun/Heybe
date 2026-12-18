"""Root Heybe CLI application and global options."""

import json
import os
import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from heybe import __version__
from heybe.core.completion import (
    SUPPORTED_SHELLS,
    completion_script,
    detect_shell,
    install_completion,
)
from heybe.core.registry import module_specs
from heybe.core.runtime import Runtime, resolve_flag
from heybe.core.typer_utils import HeybeTyper, runtime_from_context
from heybe.ui.console import is_interactive_terminal

TAGLINE = "A personal toolkit for everyday commands and automation."


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"heybe {__version__}")
        raise typer.Exit(0)


def _resolve_completion_shell() -> str:
    shell = detect_shell()
    if shell is None:
        typer.echo(
            "Could not detect shell. Supported shells: bash, zsh. "
            "Set SHELL or HEYBE_SHELL to bash or zsh.",
            err=True,
        )
        raise typer.Exit(1)
    if shell not in SUPPORTED_SHELLS:
        typer.echo(
            f"Shell '{shell}' is not supported. Supported shells: bash, zsh.",
            err=True,
        )
        raise typer.Exit(1)
    return shell


def _show_completion_callback(value: bool) -> None:
    if not value:
        return
    shell = _resolve_completion_shell()
    typer.echo(completion_script(shell))
    raise typer.Exit(0)


def _install_completion_callback(value: bool) -> None:
    if not value:
        return
    shell = _resolve_completion_shell()
    path = install_completion(shell)
    typer.echo(f"{shell} completion installed in {path}")
    typer.echo("Completion will take effect once you restart the terminal")
    raise typer.Exit(0)


app = HeybeTyper(
    name="heybe",
    help=f"{TAGLINE}\n\nRun `heybe` in a terminal to open the full-screen terminal UI.",
    invoke_without_command=True,
    add_completion=False,
    rich_markup_mode="rich",
    pretty_exceptions_enable=False,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _resolved_flags(
    *,
    verbose: bool | None,
    quiet: bool | None,
    json_output: bool | None,
    no_color: bool | None,
    no_input: bool | None,
    dry_run: bool | None,
    env: dict[str, str],
) -> dict[str, bool]:
    return {
        "verbose": resolve_flag(verbose, env, "HEYBE_VERBOSE"),
        "quiet": resolve_flag(quiet, env, "HEYBE_QUIET"),
        "json_output": resolve_flag(json_output, env, "HEYBE_JSON"),
        "no_color": resolve_flag(no_color, env, "HEYBE_NO_COLOR") or bool(env.get("NO_COLOR")),
        "no_input": resolve_flag(no_input, env, "HEYBE_NO_INPUT"),
        "dry_run": resolve_flag(dry_run, env, "HEYBE_DRY_RUN"),
    }


def _global_argv(runtime: Runtime) -> list[str]:
    argv: list[str] = []
    if runtime.verbose:
        argv.append("--verbose")
    if runtime.quiet:
        argv.append("--quiet")
    if runtime.no_color:
        argv.append("--no-color")
    if runtime.no_input:
        argv.append("--no-input")
    if runtime.dry_run:
        argv.append("--dry-run")
    if runtime.explicit_config_path is not None:
        argv.extend(["--config", str(runtime.explicit_config_path)])
    return argv


def _json_help_payload() -> dict[str, Any]:
    return {
        "name": "heybe",
        "version": __version__,
        "tagline": TAGLINE,
        "commands": [
            {"name": "tui", "summary": "Open the full-screen terminal UI."},
            *[{"name": spec.name, "summary": spec.summary} for spec in module_specs()],
        ],
    }


def _dispatch_selection(runtime: Runtime, selection: list[str]) -> None:
    dispatch_args = [*_global_argv(runtime), *selection]
    try:
        app(args=dispatch_args)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            code = 0
        if not isinstance(code, int):
            code = 1
        raise typer.Exit(code) from None


def _launch_tui(runtime: Runtime) -> None:
    from heybe.ui.tui import run_tui

    try:
        selection = run_tui(app)
    except KeyboardInterrupt:
        runtime.output.error("Cancelled.")
        raise typer.Exit(130) from None
    if selection is None:
        runtime.output.error("Cancelled.")
        raise typer.Exit(130) from None
    _dispatch_selection(runtime, selection)


@app.callback()
def main(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            expose_value=False,
            help="Show the version and exit.",
        ),
    ] = False,
    show_completion: Annotated[
        bool,
        typer.Option(
            "--show-completion",
            callback=_show_completion_callback,
            is_eager=True,
            expose_value=False,
            help="Show the bash or zsh completion script for the current shell.",
        ),
    ] = False,
    install_completion_flag: Annotated[
        bool,
        typer.Option(
            "--install-completion",
            callback=_install_completion_callback,
            is_eager=True,
            expose_value=False,
            help="Install bash or zsh completion for the current shell.",
        ),
    ] = False,
    verbose: Annotated[
        bool | None,
        typer.Option("--verbose", "-v", is_flag=True, help="Enable verbose diagnostics on stderr."),
    ] = None,
    quiet: Annotated[
        bool | None,
        typer.Option("--quiet", "-q", is_flag=True, help="Suppress informational output."),
    ] = None,
    json_output: Annotated[
        bool | None,
        typer.Option("--json", is_flag=True, help="Emit machine-readable JSON to stdout."),
    ] = None,
    no_color: Annotated[
        bool | None,
        typer.Option("--no-color", is_flag=True, help="Disable colored output."),
    ] = None,
    no_input: Annotated[
        bool | None,
        typer.Option(
            "--no-input", is_flag=True, help="Never prompt for input or open the terminal UI."
        ),
    ] = None,
    dry_run: Annotated[
        bool | None,
        typer.Option(
            "--dry-run", is_flag=True, help="Show what would happen without side effects."
        ),
    ] = None,
    config: Annotated[
        str | None,
        typer.Option("--config", metavar="PATH", help="Path to config.toml."),
    ] = None,
) -> None:
    """Root command callback."""

    env = dict(os.environ)
    flags = _resolved_flags(
        verbose=verbose,
        quiet=quiet,
        json_output=json_output,
        no_color=no_color,
        no_input=no_input,
        dry_run=dry_run,
        env=env,
    )
    config_override = Path(config).expanduser() if config else None

    if ctx.invoked_subcommand is None:
        interactive = (
            is_interactive_terminal() and not flags["no_input"] and not flags["json_output"]
        )
        if not interactive:
            if flags["json_output"]:
                sys.stdout.write(
                    json.dumps(_json_help_payload(), indent=2, ensure_ascii=False) + "\n"
                )
                sys.stdout.flush()
            else:
                typer.echo(ctx.get_help())
            return
        runtime = Runtime.create(
            env=env,
            config_override=config_override,
            **flags,
        )
        ctx.obj = runtime
        _launch_tui(runtime)
        return

    runtime = Runtime.create(
        env=env,
        config_override=config_override,
        **flags,
    )
    ctx.obj = runtime


@app.command("tui")
def tui_command(ctx: typer.Context) -> None:
    """Open the full-screen terminal UI."""

    runtime = runtime_from_context(ctx)
    if runtime.no_input:
        runtime.output.error(
            "TUI cannot run with --no-input.",
            hint="Run 'heybe tui' interactively without --no-input.",
        )
        raise typer.Exit(2)
    if runtime.json_output:
        runtime.output.error(
            "TUI cannot run with --json.",
            hint="Run 'heybe tui' without --json.",
        )
        raise typer.Exit(2)
    if not is_interactive_terminal():
        runtime.output.error(
            "TUI requires an interactive terminal.",
            hint="Open a terminal and run 'heybe tui'.",
        )
        raise typer.Exit(2)
    _launch_tui(runtime)


def _register_modules() -> None:
    for spec in module_specs():
        app.add_typer(spec.load_app(), name=spec.name)


_register_modules()
