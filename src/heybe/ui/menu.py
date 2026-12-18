"""Command metadata helpers for the interactive TUI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from typer.main import get_command

from heybe.core.registry import module_specs


@dataclass(frozen=True)
class MenuParam:
    name: str
    options: tuple[str, ...]
    required: bool
    is_flag: bool
    is_option: bool
    help_text: str | None
    metavar: str | None

    @property
    def display_name(self) -> str:
        if self.is_option and self.options:
            long_option = next(
                (opt for opt in self.options if opt.startswith("--")), self.options[0]
            )
            return long_option
        return self.metavar or self.name.upper()

    @property
    def primary_flag(self) -> str:
        if self.options:
            return next((opt for opt in self.options if opt.startswith("--")), self.options[0])
        return f"--{self.name.replace('_', '-')}"


@dataclass(frozen=True)
class MenuCommand:
    group: str
    path: tuple[str, ...]
    summary: str
    params: tuple[MenuParam, ...]

    @property
    def full_path(self) -> tuple[str, ...]:
        return (self.group, *self.path)


def _first_line(value: str | None) -> str:
    if not value:
        return ""
    for line in value.strip().splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _extract_params(command: Any) -> tuple[MenuParam, ...]:
    params: list[MenuParam] = []
    for param in getattr(command, "params", ()) or ():
        name = str(getattr(param, "name", ""))
        if not name or name.startswith("global_") or name == "help":
            continue
        if bool(getattr(param, "hidden", False)):
            continue
        options = tuple(str(opt) for opt in (getattr(param, "opts", ()) or ()))
        is_option = any(opt.startswith("-") for opt in options)
        required = bool(getattr(param, "required", False))
        is_flag = bool(getattr(param, "is_flag", False))
        help_text = _first_line(getattr(param, "help", None)) or None
        metavar = getattr(param, "metavar", None)
        params.append(
            MenuParam(
                name=name,
                options=options,
                required=required,
                is_flag=is_flag,
                is_option=is_option,
                help_text=help_text,
                metavar=str(metavar) if metavar else None,
            )
        )
    return tuple(params)


def _root_commands(root_app: Any) -> dict[str, Any]:
    click_command = get_command(root_app)
    commands = getattr(click_command, "commands", None)
    return dict(commands) if commands else {}


def _walk_group(group_name: str, group_command: Any) -> list[MenuCommand]:
    entries: list[MenuCommand] = []

    def walk(command: Any, prefix: tuple[str, ...]) -> None:
        subcommands = getattr(command, "commands", None)
        if subcommands:
            for name, child in subcommands.items():
                if bool(getattr(child, "hidden", False)):
                    continue
                walk(child, (*prefix, name))
            return
        if not prefix:
            return
        summary = _first_line(
            getattr(command, "help", None)
            or getattr(command, "short_help", None)
            or getattr(command, "__doc__", None)
        )
        entries.append(
            MenuCommand(
                group=group_name,
                path=prefix,
                summary=summary,
                params=_extract_params(command),
            )
        )

    walk(group_command, ())
    return entries


def collect_commands(root_app: Any) -> dict[str, list[MenuCommand]]:
    """Collect leaf commands for each built-in module from the Typer tree."""

    root_commands = _root_commands(root_app)
    collected: dict[str, list[MenuCommand]] = {}
    for spec in module_specs():
        group_command = root_commands.get(spec.name)
        if group_command is None:
            continue
        collected[spec.name] = _walk_group(spec.name, group_command)
    return collected
