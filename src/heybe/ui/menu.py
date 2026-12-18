"""Interactive Questionary menu built from the registered Typer command tree."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from typer.main import get_command

from heybe.core.registry import module_specs


class MenuIO(Protocol):
    def select(
        self,
        message: str,
        choices: Sequence[tuple[str, str]],
        *,
        default: str | None = None,
    ) -> str | None: ...

    def text(self, message: str, default: str = "") -> str | None: ...


class QuestionaryMenuIO:
    """Default interactive IO implemented with Questionary."""

    def select(
        self,
        message: str,
        choices: Sequence[tuple[str, str]],
        *,
        default: str | None = None,
    ) -> str | None:
        import questionary
        from questionary import Choice

        question = questionary.select(
            message,
            choices=[Choice(title=label, value=value) for label, value in choices],
            default=default,
            use_search_filter=True,
        )
        answer = question.ask()
        return str(answer) if answer is not None else None

    def text(self, message: str, default: str = "") -> str | None:
        import questionary

        answer = questionary.text(message, default=default).ask()
        return str(answer) if answer is not None else None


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


def group_choices() -> list[tuple[str, str]]:
    """Return (label, value) choices for top-level command groups."""

    specs = module_specs()
    choices: list[tuple[str, str]] = []
    for spec in specs:
        choices.append((f"{spec.name:<10} {spec.summary}", spec.name))
    return choices


def format_arguments(command: MenuCommand, values: dict[str, str]) -> list[str]:
    argv = list(command.path)
    for param in command.params:
        if param.name not in values:
            continue
        value = values[param.name]
        if param.is_option:
            if param.is_flag:
                if value.lower() in {"1", "true", "yes", "y", "on"}:
                    argv.append(param.primary_flag)
            else:
                argv.extend([param.primary_flag, value])
        else:
            argv.append(value)
    return argv


def choose_command(
    root_app: Any,
    menu_io: MenuIO | None = None,
) -> list[str] | None:
    """Interactively select a command group and command, prompting required params."""

    io = menu_io or QuestionaryMenuIO()
    tree = collect_commands(root_app)
    available_groups = [(label, value) for label, value in group_choices() if value in tree]
    if not available_groups:
        return None
    group = io.select(
        "What would you like to do?",
        [*available_groups, ("Exit", "__exit__")],
    )
    if group is None or group == "__exit__":
        return None
    commands = tree.get(group, [])
    if not commands:
        return None
    command_choices: list[tuple[str, str]] = []
    command_by_value: dict[str, MenuCommand] = {}
    for command in commands:
        path_label = " ".join(command.path)
        label = f"{path_label:<28} {command.summary}".rstrip()
        value = " ".join(command.path)
        command_choices.append((label, value))
        command_by_value[value] = command
    selected = io.select(
        f"Select a {group} command:",
        [*command_choices, ("Exit", "__exit__")],
    )
    if selected is None or selected == "__exit__":
        return None
    command = command_by_value.get(selected)
    if command is None:
        return None

    values: dict[str, str] = {}
    for param in command.params:
        if not param.required or param.is_flag:
            continue
        prompt = param.display_name
        if param.help_text:
            prompt = f"{prompt} — {param.help_text}"
        answer = io.text(prompt, "")
        while answer is None or answer == "":
            if answer is None:
                return None
            answer = io.text(f"{prompt} (required)", "")
        values[param.name] = answer
    return [command.group, *format_arguments(command, values)]
