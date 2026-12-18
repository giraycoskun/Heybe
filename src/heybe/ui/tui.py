"""Full-screen Textual command browser for the Heybe CLI."""

from __future__ import annotations

import shlex
from typing import Any, ClassVar

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.geometry import Size
from textual.widget import Widget
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from heybe import __version__
from heybe.core.registry import module_specs
from heybe.ui.ascii_logo import canvas_content_height, compose_logo_canvas
from heybe.ui.menu import MenuCommand, MenuParam, collect_commands


class DetailCanvas(Widget):
    """Render command details over the dim ASCII-art Kilim logo."""

    def __init__(self) -> None:
        super().__init__(id="command-detail")
        self._overlay = Text()

    def set_content(self, content: Text) -> None:
        self._overlay = content
        self.clear_cached_dimensions()
        self.refresh(layout=True)

    def get_content_height(self, container: Size, viewport: Size, width: int) -> int:
        required = canvas_content_height(self._overlay, width=max(1, width))
        return max(required, container.height)

    def render(self) -> Text:
        width = self.size.width or 58
        height = self.size.height or 22
        return compose_logo_canvas(self._overlay, width=width, height=height)


class HeybeTUI(App[list[str] | None]):
    """Searchable command browser with a Kilim ASCII-art background."""

    TITLE = "Heybe"
    SUB_TITLE = f"v{__version__}"

    CSS = """
    Screen {
        background: #070b16;
    }

    #topbar {
        dock: top;
        height: 3;
        padding: 0 2;
        background: #0a1020;
        border-bottom: solid #26315f;
    }

    #brand {
        width: 1fr;
        content-align: left middle;
    }

    #tagline {
        width: auto;
        content-align: right middle;
        color: #7583a9;
    }

    #body {
        height: 1fr;
        padding: 0 2;
    }

    #sidebar {
        width: 40%;
        min-width: 34;
        max-width: 58;
        height: 100%;
        margin-right: 1;
        padding: 1;
        background: #0a1020;
        border: round #2c3a74;
    }

    #sidebar-title {
        height: 1;
        color: #9fb0ff;
        text-style: bold;
    }

    #sidebar-count {
        height: 1;
        color: #6e7ca3;
    }

    #search {
        margin: 1 0;
    }

    Input {
        background: #0e152b;
        border: tall #2c3a74;
        color: #f4f7ff;
    }

    Input:focus {
        border: tall #6674ff;
    }

    Input:disabled {
        color: #6e7ca3;
        border: tall #1f2a4d;
    }

    #command-list {
        height: 1fr;
        padding: 0;
        background: transparent;
        border: none;
    }

    #command-list > .option-list--option {
        padding: 0 1;
    }

    #command-list > .option-list--option-highlighted {
        background: #2c3a74;
        color: #ffffff;
    }

    #main-panel {
        width: 1fr;
        height: 100%;
        padding: 1 2;
        background: #0a1020;
        border: round #2c3a74;
    }

    #detail-scroll {
        height: 1fr;
        width: 1fr;
        background: transparent;
        overflow-x: hidden;
        overflow-y: auto;
        scrollbar-size-vertical: 1;
        scrollbar-background: #0a1020;
        scrollbar-color: #2c3a74;
        scrollbar-color-hover: #4b5ea1;
        scrollbar-color-active: #6674ff;
    }

    #command-detail {
        width: 1fr;
        height: auto;
    }

    #args-label {
        height: 1;
        margin-top: 1;
        color: #9fb0ff;
        text-style: bold;
    }

    #arg-input {
        margin-top: 0;
    }

    #command-preview {
        height: 1;
        margin-top: 1;
        color: #7c89a8;
    }

    #footer {
        dock: bottom;
        height: 1;
        padding: 0 2;
        background: #070b16;
    }

    #footer-keys {
        width: 1fr;
    }

    #footer-actions {
        width: auto;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("slash", "focus_search", "Search", show=False),
        Binding("ctrl+f", "focus_search", "Search", show=False),
        Binding("escape", "go_back", "Back", show=False),
        Binding("ctrl+r", "run_selected", "Run", show=False),
        Binding("ctrl+c", "quit_tui", "Quit", show=False, priority=True),
    ]

    def __init__(self, root_app: Any) -> None:
        super().__init__()
        self._root_app = root_app
        self._commands: list[MenuCommand] = []
        self._visible_commands: list[MenuCommand] = []
        self._selected: MenuCommand | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            brand = Text()
            brand.append(">_ ", style="bold #9be7ff")
            brand.append("HEYBE  ", style="bold #ffffff")
            brand.append(f"v{__version__}  ", style="#8f9cc0")
            brand.append("/  command studio", style="#6f7da6")
            yield Static(brand, id="brand")
            yield Static("Python CLI toolkit", id="tagline")
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield Static(Text("COMMANDS", style="bold #9fb0ff"), id="sidebar-title")
                yield Static(id="sidebar-count")
                yield Input(placeholder="Search commands...", id="search")
                yield OptionList(id="command-list")
            with Vertical(id="main-panel"):
                with VerticalScroll(id="detail-scroll"):
                    yield DetailCanvas()
                yield Static(Text("ARGUMENTS", style="bold #9fb0ff"), id="args-label")
                yield Input(
                    placeholder="Type arguments, then press Enter...",
                    id="arg-input",
                )
                yield Static(id="command-preview")
        with Horizontal(id="footer"):
            keys = Text()
            keys.append("Up/Down ", style="bold #9be7ff")
            keys.append("browse  ", style="#7583a9")
            keys.append("Enter ", style="bold #9be7ff")
            keys.append("select/run  ", style="#7583a9")
            keys.append("/ or ^F ", style="bold #9be7ff")
            keys.append("search  ", style="#7583a9")
            keys.append("Esc ", style="bold #9be7ff")
            keys.append("back", style="#7583a9")
            yield Static(keys, id="footer-keys")
            actions = Text()
            actions.append("^R ", style="bold #9be7ff")
            actions.append("run  ", style="#7583a9")
            actions.append("^C ", style="bold #9be7ff")
            actions.append("quit", style="#7583a9")
            yield Static(actions, id="footer-actions")

    @property
    def commands(self) -> list[MenuCommand]:
        return list(self._commands)

    @property
    def visible_commands(self) -> list[MenuCommand]:
        return list(self._visible_commands)

    @property
    def selected_command(self) -> MenuCommand | None:
        return self._selected

    def on_mount(self) -> None:
        tree = collect_commands(self._root_app)
        self._commands = [command for spec in module_specs() for command in tree.get(spec.name, [])]
        group_count = len({command.group for command in self._commands})
        self.query_one("#sidebar-count", Static).update(
            Text(f"{len(self._commands)} commands · {group_count} modules", style="#6e7ca3")
        )
        self._apply_filter("")
        if self._commands:
            self.query_one("#command-list", OptionList).focus()

    def _search_haystack(self, command: MenuCommand) -> str:
        param_text = []
        for param in command.params:
            param_text.extend([param.name, *param.options, param.help_text or ""])
        return " ".join([command.group, *command.path, command.summary, *param_text]).lower()

    def _apply_filter(self, query: str) -> None:
        tokens = query.lower().split()
        if tokens:
            matches: list[tuple[int, int, MenuCommand]] = []
            for order, command in enumerate(self._commands):
                if not all(token in self._search_haystack(command) for token in tokens):
                    continue
                path_text = f"{command.group} {' '.join(command.path)}".lower()
                score = sum(1 for token in tokens if token in path_text)
                matches.append((-score, order, command))
            matches.sort(key=lambda item: (item[0], item[1]))
            visible = [command for _, _, command in matches]
        else:
            visible = list(self._commands)
        self._visible_commands = visible
        option_list = self.query_one("#command-list", OptionList)
        option_list.clear_options()
        if not visible:
            option_list.add_option(Option("No matching commands", id="none", disabled=True))
            self._selected = None
            args_input = self.query_one("#arg-input", Input)
            args_input.value = ""
            args_input.disabled = True
            args_input.placeholder = "No command selected"
            self._update_detail(None)
            self._update_preview()
            return
        options: list[Option] = []
        for index, command in enumerate(visible):
            label = Text()
            label.append(f"{command.group:<7}", style="bold #7d9cff")
            label.append("  ")
            label.append(" ".join(command.path), style="bold #f4f7ff")
            options.append(Option(label, id=str(index)))
        option_list.add_options(options)
        option_list.highlighted = 0
        self._select_command(visible[0])

    def _select_command(self, command: MenuCommand) -> None:
        changed = self._selected != command
        self._selected = command
        self._update_detail(command)
        args_input = self.query_one("#arg-input", Input)
        args_input.disabled = False
        if changed and args_input.value:
            args_input.value = ""
        required = []
        for param in command.params:
            if not param.required:
                continue
            if param.is_option:
                metavar = param.metavar or param.name.upper()
                required.append(f"{param.primary_flag} {metavar}".strip())
            else:
                required.append(param.display_name)
        if required:
            args_input.placeholder = "Required: " + " ".join(required) + "  (then optional flags)"
        else:
            args_input.placeholder = "Optional arguments, flags, or values"
        self._update_preview()

    def _format_param(self, param: MenuParam) -> Text:
        text = Text()
        if param.is_option:
            flags = " / ".join(param.options) or param.primary_flag
            if param.is_flag:
                text.append(flags + "  ", style="bold #9be7ff")
            else:
                metavar = param.metavar or param.name.upper()
                text.append(flags + " ", style="bold #9be7ff")
                text.append(metavar + "  ", style="#e4ebff")
        else:
            text.append(param.display_name + "  ", style="bold #9be7ff")
        if param.required:
            text.append("required\n", style="bold #ffb86b")
        else:
            text.append("optional\n", style="#7c89a8")
        if param.help_text:
            text.append(f"    {param.help_text}\n", style="#9aa7c7")
        return text

    def _update_detail(self, command: MenuCommand | None) -> None:
        detail = self.query_one("#command-detail", DetailCanvas)
        scroll = self.query_one("#detail-scroll", VerticalScroll)
        if command is None:
            detail.set_content(
                Text(
                    "No matching commands.\n\nTry a different search or press Esc to clear it.",
                    style="#b5c0df",
                )
            )
            scroll.scroll_home(animate=False)
            return

        text = Text()
        text.append(f"{command.group} / {' '.join(command.path)}", style="bold #ffffff")
        text.append("\n")
        text.append(command.summary or "No description available.", style="#c4cee8")
        text.append("\n\n")
        text.append("SYNOPSIS\n", style="bold #91aaff")
        text.append(f"heybe {command.group} {' '.join(command.path)}", style="#e6ecff")
        positional = [param for param in command.params if not param.is_option]
        if any(param.is_option for param in command.params):
            text.append(" [OPTIONS]")
        for param in positional:
            if param.required:
                text.append(f" {param.display_name}")
            else:
                text.append(f" [{param.display_name}]")
        text.append("\n\n")
        text.append("PARAMETERS\n", style="bold #91aaff")
        if not command.params:
            text.append("No command-specific parameters.\n", style="#8e9bbb")
        for param in command.params:
            text.append("  ")
            text.append_text(self._format_param(param))
        text.append("\n")
        text.append(
            "Press Enter on a command to focus arguments; press Enter again to run.",
            style="#8794b5",
        )
        detail.set_content(text)
        scroll.scroll_home(animate=False)

    def _update_preview(self) -> None:
        preview = self.query_one("#command-preview", Static)
        if self._selected is None:
            preview.update("")
            return
        command = " ".join((self._selected.group, *self._selected.path))
        args = self.query_one("#arg-input", Input).value.strip()
        command_line = f"heybe {command} {args}".rstrip()
        preview.update(
            Text.assemble(("preview  ", "bold #6f7da6"), (f"$ {command_line}", "#aeb9d6"))
        )

    def _command_for_option(self, option_id: str | None) -> MenuCommand | None:
        if option_id is None or not option_id.isdigit():
            return None
        index = int(option_id)
        if 0 <= index < len(self._visible_commands):
            return self._visible_commands[index]
        return None

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        command = self._command_for_option(event.option.id)
        if command is not None:
            self._select_command(command)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        command = self._command_for_option(event.option.id)
        if command is None:
            return
        self._select_command(command)
        self.query_one("#arg-input", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search":
            self._apply_filter(event.value)
        elif event.input.id == "arg-input":
            self._update_preview()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search":
            self.query_one("#command-list", OptionList).focus()
        elif event.input.id == "arg-input":
            self.action_run_selected()

    def action_focus_search(self) -> None:
        search = self.query_one("#search", Input)
        search.focus()
        search.cursor_position = len(search.value)

    def action_go_back(self) -> None:
        search = self.query_one("#search", Input)
        args_input = self.query_one("#arg-input", Input)
        if search.value and self.focused is not args_input:
            search.value = ""
            self._apply_filter("")
        self.query_one("#command-list", OptionList).focus()

    def action_run_selected(self) -> None:
        if self._selected is None:
            return
        raw_args = self.query_one("#arg-input", Input).value
        try:
            extra_args = shlex.split(raw_args)
        except ValueError as exc:
            self.query_one("#command-preview", Static).update(
                Text(f"Invalid arguments: {exc}", style="bold #ff8e8e")
            )
            return
        self.exit(result=[*self._selected.full_path, *extra_args])

    def action_quit_tui(self) -> None:
        self.exit(None)


def run_tui(root_app: Any) -> list[str] | None:
    """Launch the TUI and return selected CLI arguments, or None when cancelled."""

    return HeybeTUI(root_app).run()
