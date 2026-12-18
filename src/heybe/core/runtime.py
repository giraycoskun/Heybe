"""Invocation-scoped runtime state."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from heybe.core.config import HeybeConfig, load_config
from heybe.core.paths import AppPaths
from heybe.core.process import ProcessRunner
from heybe.ui.console import Output

_TRUTHY_VALUES = {"1", "true", "yes", "on"}


def env_flag(env: Mapping[str, str], name: str) -> bool:
    value = env.get(name, "").strip().lower()
    return value in _TRUTHY_VALUES


def resolve_flag(cli_value: bool | None, env: Mapping[str, str], env_name: str) -> bool:
    if cli_value is not None:
        return bool(cli_value)
    return env_flag(env, env_name)


class Runtime:
    """Explicit dependencies passed to CLI command implementations."""

    def __init__(
        self,
        *,
        paths: AppPaths,
        output: Output,
        env: Mapping[str, str],
        explicit_config_path: Path | None = None,
    ) -> None:
        self.paths = paths
        self.output = output
        self.env = dict(env)
        self.explicit_config_path = explicit_config_path
        self._config: HeybeConfig | None = None
        self._processes: ProcessRunner | None = None

    @classmethod
    def create(
        cls,
        *,
        env: Mapping[str, str] | None = None,
        config_override: Path | None = None,
        json_output: bool = False,
        verbose: bool = False,
        quiet: bool = False,
        no_color: bool = False,
        no_input: bool = False,
        dry_run: bool = False,
    ) -> Runtime:
        env_map = dict(os.environ if env is None else env)
        paths = AppPaths.from_env(env_map, config_override=config_override)
        resolved_no_color = no_color or bool(env_map.get("NO_COLOR"))
        output = Output(
            json_output=json_output,
            no_color=resolved_no_color,
            quiet=quiet,
            verbose=verbose,
            dry_run=dry_run,
            no_input=no_input,
        )
        return cls(
            paths=paths,
            output=output,
            env=env_map,
            explicit_config_path=config_override.expanduser() if config_override else None,
        )

    @property
    def json_output(self) -> bool:
        return self.output.json_output

    @property
    def quiet(self) -> bool:
        return self.output.quiet

    @property
    def verbose(self) -> bool:
        return self.output.verbose

    @property
    def dry_run(self) -> bool:
        return self.output.dry_run

    @property
    def no_input(self) -> bool:
        return self.output.no_input

    @property
    def no_color(self) -> bool:
        return self.output.no_color

    @property
    def config(self) -> HeybeConfig:
        if self._config is None:
            self._config = load_config(self.paths.config_file, self.env)
        return self._config

    @property
    def processes(self) -> ProcessRunner:
        if self._processes is None:
            self._processes = ProcessRunner(base_env=self.env)
        return self._processes

    def apply_global_options(
        self,
        *,
        json_output: bool | None = None,
        verbose: bool | None = None,
        quiet: bool | None = None,
        no_color: bool | None = None,
        no_input: bool | None = None,
        dry_run: bool | None = None,
        config_path: str | Path | None = None,
    ) -> None:
        if config_path is not None:
            resolved = Path(config_path).expanduser()
            if resolved != self.paths.config_file:
                self.paths = replace(self.paths, config_file=resolved)
                self.explicit_config_path = resolved
                self._config = None
        self.output.configure(
            json_output=json_output,
            verbose=verbose,
            quiet=quiet,
            no_color=True if no_color else None,
            no_input=no_input,
            dry_run=dry_run,
        )

    def heybe_command(self) -> tuple[str, ...]:
        """Return an absolute invocation of the Heybe executable."""

        override = self.env.get("HEYBE_EXECUTABLE", "").strip()
        if override:
            return (str(Path(override).expanduser().resolve()),)
        found = shutil.which("heybe", path=self.env.get("PATH"))
        if found:
            return (str(Path(found).resolve()),)
        return (str(Path(sys.executable).resolve()), "-m", "heybe")


def get_runtime(ctx: Any) -> Runtime | None:
    """Find the Runtime stored on the current Typer/Click context."""

    obj = getattr(ctx, "obj", None)
    if isinstance(obj, Runtime):
        return obj
    find_root = getattr(ctx, "find_root", None)
    if callable(find_root):
        try:
            root_ctx = find_root()
        except Exception:
            root_ctx = None
        root_obj = getattr(root_ctx, "obj", None)
        if isinstance(root_obj, Runtime):
            return root_obj
    parent = getattr(ctx, "parent", None)
    while parent is not None:
        obj = getattr(parent, "obj", None)
        if isinstance(obj, Runtime):
            return obj
        parent = getattr(parent, "parent", None)
    return None
