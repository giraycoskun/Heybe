"""Full-screen Textual command browser for the Heybe CLI."""

from __future__ import annotations

import shlex
from typing import Any, ClassVar

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.geometry import Size
from textual.selection import Selection
from textual.widget import Widget
from textual.widgets import Checkbox, Input, OptionList, Static
from textual.widgets.option_list import Option

from heybe import __version__
from heybe.ui.ascii_logo import (
    canvas_content_height,
    compose_logo_canvas,
    compose_overlay_canvas,
)
from heybe.ui.menu import MenuCommand, MenuGroup, MenuParam, collect_groups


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
        return canvas_content_height(self._overlay, width=max(1, width))

    def get_selection(self, selection: Selection) -> tuple[str, str] | None:
        width = self.size.width or 58
        height = self.size.height or 22
        plain = compose_overlay_canvas(self._overlay, width=width, height=height)
        return selection.extract(plain.plain), "\n"

    def render(self) -> Text:
        width = self.size.width or 58
        height = self.size.height or 22
        return compose_logo_canvas(self._overlay, width=width, height=height)


class ArgumentForm(Vertical):
    """Per-parameter inputs and flag checkboxes for the selected command."""

    def __init__(self) -> None:
        super().__init__(id="args-form")
        self._params: tuple[MenuParam, ...] = ()
        self._message = "Select a command to configure arguments."
        self._widgets: dict[str, Input | Checkbox] = {}

    def set_params(self, params: tuple[MenuParam, ...], *, message: str | None = None) -> None:
        self._params = tuple(params)
        if message is not None:
            self._message = message
        self._widgets = {}
        self.refresh(recompose=True)

    def _label_text(self, param: MenuParam) -> Text:
        text = Text()
        if param.is_option:
            flags = " / ".join(param.options) or param.primary_flag
            text.append(flags, style="bold #9be7ff")
            if not param.is_flag:
                metavar = param.metavar or param.name.upper()
                text.append("  " + metavar, style="#e4ebff")
        else:
            text.append(param.display_name, style="bold #9be7ff")
        text.append("  ")
        if param.required:
            text.append("required", style="bold #ffb86b")
        else:
            default_text = param.default_text
            status = "optional"
            if default_text is not None:
                status += f" · default: {default_text}"
            text.append(status, style="#7c89a8")
        if param.multiple or param.nargs == -1:
            text.append(" · multiple values", style="#7c89a8")
        return text

    def _placeholder(self, param: MenuParam) -> str:
        prefix = "Required" if param.required else f"Optional · default: {param.default_text}"
        if param.help_text:
            return f"{prefix} · {param.help_text}"
        return prefix

    def compose(self) -> ComposeResult:
        self._widgets = {}
        if not self._params:
            yield Static(Text(self._message, style="#6e7ca3"), classes="form-empty")
            return
        for param in self._params:
            yield Static(self._label_text(param), classes="field-label")
            if param.is_flag:
                label = param.help_text or f"Enable {param.primary_flag}"
                widget: Input | Checkbox = Checkbox(
                    label,
                    value=bool(param.default),
                    id=f"field-{param.name}",
                    classes="field-flag",
                    compact=True,
                )
            else:
                widget = Input(
                    placeholder=self._placeholder(param),
                    id=f"field-{param.name}",
                    classes="field-input",
                )
            self._widgets[param.name] = widget
            yield widget

    def values(self) -> dict[str, str | bool]:
        values: dict[str, str | bool] = {}
        for name, widget in self._widgets.items():
            if isinstance(widget, Checkbox):
                values[name] = bool(widget.value)
            else:
                values[name] = widget.value
        return values

    def focus_first_field(self) -> bool:
        if not self._params:
            return False
        widget = self._widgets.get(self._params[0].name)
        if widget is not None and widget.is_mounted:
            widget.focus()
            return True
        return False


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

    #main-scroll {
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

    #args-form {
        width: 1fr;
        height: auto;
        background: transparent;
    }

    .field-label {
        width: 1fr;
        height: auto;
        margin-top: 1;
    }

    .field-input {
        width: 1fr;
        margin-top: 0;
    }

    .field-flag {
        width: 1fr;
        height: 1;
        padding: 0;
        border: none;
        background: transparent;
        color: #e4ebff;
    }

    .field-flag:focus {
        background: #152244;
        border: none;
    }

    .field-flag > .toggle--button {
        color: #6f7da6;
        background: #16213e;
    }

    .field-flag.-on > .toggle--button {
        color: #06101b;
        background: #5fe3a6;
    }

    .form-empty {
        width: 1fr;
        height: auto;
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
        Binding("ctrl+y", "copy", "Copy", show=False, priority=True),
        Binding("super+c", "copy", "Copy", show=False, priority=True),
        Binding("ctrl+c", "copy_or_cancel", "Copy / Cancel", show=False, priority=True),
    ]

    def __init__(self, root_app: Any) -> None:
        super().__init__()
        self._root_app = root_app
        self._groups: list[MenuGroup] = []
        self._commands: list[MenuCommand] = []
        self._visible_groups: list[MenuGroup] = []
        self._visible_commands: list[MenuCommand] = []
        self._current_group: MenuGroup | None = None
        self._view = "groups"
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
                with VerticalScroll(id="main-scroll"):
                    yield DetailCanvas()
                    yield Static(Text("ARGUMENTS", style="bold #9fb0ff"), id="args-label")
                    yield ArgumentForm()
                yield Static(id="command-preview")
        with Horizontal(id="footer"):
            keys = Text()
            keys.append("Up/Down ", style="bold #9be7ff")
            keys.append("browse  ", style="#7583a9")
            keys.append("Enter ", style="bold #9be7ff")
            keys.append("select  ", style="#7583a9")
            keys.append("/ ", style="bold #9be7ff")
            keys.append("search  ", style="#7583a9")
            keys.append("Esc ", style="bold #9be7ff")
            keys.append("back", style="#7583a9")
            yield Static(keys, id="footer-keys")
            actions = Text()
            actions.append("^R ", style="bold #9be7ff")
            actions.append("run  ", style="#7583a9")
            actions.append("^Y ", style="bold #9be7ff")
            actions.append("copy  ", style="#7583a9")
            actions.append("^C ", style="bold #9be7ff")
            actions.append("quit", style="#7583a9")
            yield Static(actions, id="footer-actions")

    @property
    def view(self) -> str:
        return self._view

    @property
    def groups(self) -> list[MenuGroup]:
        return list(self._groups)

    @property
    def visible_groups(self) -> list[MenuGroup]:
        return list(self._visible_groups)

    @property
    def current_group(self) -> MenuGroup | None:
        return self._current_group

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
        self._groups = list(collect_groups(self._root_app))
        self._commands = [command for group in self._groups for command in group.commands]
        self._apply_group_filter("")
        self.query_one("#command-list", OptionList).focus()

    def _search_haystack(self, command: MenuCommand) -> str:
        param_text = []
        for param in command.params:
            param_text.extend([param.name, *param.options, param.help_text or ""])
        return " ".join([command.group, *command.path, command.summary, *param_text]).lower()

    def _group_haystack(self, group: MenuGroup) -> str:
        parts = [group.name, group.summary]
        for command in group.commands:
            parts.extend([" ".join(command.path), command.summary])
        return " ".join(parts).lower()

    def _set_sidebar(self, title: str, meta: str, placeholder: str) -> None:
        self.query_one("#sidebar-title", Static).update(Text(title, style="bold #9fb0ff"))
        self.query_one("#sidebar-count", Static).update(Text(meta, style="#6e7ca3"))
        self.query_one("#search", Input).placeholder = placeholder

    def _clear_args_form(self, message: str) -> None:
        form = self.query_one("#args-form", ArgumentForm)
        form.set_params((), message=message)
        self._selected = None
        self._update_preview()

    def _set_detail_message(self, message: str) -> None:
        detail = self.query_one("#command-detail", DetailCanvas)
        detail.set_content(Text(message, style="#b5c0df"))
        self.query_one("#main-scroll", VerticalScroll).scroll_home(animate=False)

    def _update_group_detail(self, group: MenuGroup) -> None:
        detail = self.query_one("#command-detail", DetailCanvas)
        text = Text()
        text.append(group.name, style="bold #ffffff")
        text.append(" / command group\n", style="#c4cee8")
        text.append(group.summary or "No description available.", style="#c4cee8")
        text.append(f"\n\n{len(group.commands)} commands\n\n", style="#8794b5")
        text.append("COMMANDS\n", style="bold #91aaff")
        if not group.commands:
            text.append("No commands in this group.\n", style="#8e9bbb")
        for command in group.commands:
            text.append(f"  {' '.join(command.path)}", style="bold #e6ecff")
            if command.summary:
                text.append(f"  {command.summary}", style="#8794b5")
            text.append("\n")
        text.append("\nPress Enter to open this group.", style="#8794b5")
        detail.set_content(text)
        self.query_one("#main-scroll", VerticalScroll).scroll_home(animate=False)

    def _apply_group_filter(self, query: str) -> None:
        tokens = query.lower().split()
        if tokens:
            matches: list[tuple[int, int, MenuGroup]] = []
            for order, group in enumerate(self._groups):
                haystack = self._group_haystack(group)
                if not all(token in haystack for token in tokens):
                    continue
                score = sum(2 for token in tokens if token in group.name.lower())
                matches.append((-score, order, group))
            matches.sort(key=lambda item: (item[0], item[1]))
            groups = [group for _, _, group in matches]
        else:
            groups = list(self._groups)
        self._view = "groups"
        self._current_group = None
        self._visible_groups = groups
        self._visible_commands = []
        option_list = self.query_one("#command-list", OptionList)
        option_list.clear_options()
        meta = (
            f"{len(groups)} of {len(self._groups)} groups · {len(self._commands)} commands"
            if tokens
            else f"{len(self._groups)} groups · {len(self._commands)} commands"
        )
        self._set_sidebar("COMMAND GROUPS", meta, "Search command groups...")
        if not groups:
            option_list.add_option(Option("No matching groups", id="none", disabled=True))
            self._clear_args_form("No group selected")
            self._set_detail_message(
                "No matching groups.\n\nTry a different search or press Esc to clear it."
            )
            return
        options: list[Option] = []
        for index, group in enumerate(groups):
            label = Text()
            label.append(f"{group.name:<9}", style="bold #7d9cff")
            label.append("  ")
            label.append(f"{len(group.commands)} commands", style="#7c89a8")
            options.append(Option(label, id=f"g{index}"))
        option_list.add_options(options)
        option_list.highlighted = 0
        self._clear_args_form("Open a group and select a command to configure arguments.")
        self._update_group_detail(groups[0])

    def _enter_group(self, group: MenuGroup) -> None:
        self._view = "commands"
        self._current_group = group
        search = self.query_one("#search", Input)
        if search.value:
            search.value = ""
        self._apply_command_filter("")
        self.query_one("#command-list", OptionList).focus()

    def _show_groups(self) -> None:
        self._view = "groups"
        self._current_group = None
        search = self.query_one("#search", Input)
        if search.value:
            search.value = ""
        self._apply_group_filter("")
        self.query_one("#command-list", OptionList).focus()

    def _apply_command_filter(self, query: str) -> None:
        group = self._current_group
        if group is None:
            return
        tokens = query.lower().split()
        if tokens:
            matches: list[tuple[int, int, MenuCommand]] = []
            for order, command in enumerate(group.commands):
                if not all(token in self._search_haystack(command) for token in tokens):
                    continue
                path_text = f"{command.group} {' '.join(command.path)}".lower()
                score = sum(1 for token in tokens if token in path_text)
                matches.append((-score, order, command))
            matches.sort(key=lambda item: (item[0], item[1]))
            visible = [command for _, _, command in matches]
        else:
            visible = list(group.commands)
        self._visible_commands = visible
        self._visible_groups = []
        option_list = self.query_one("#command-list", OptionList)
        option_list.clear_options()
        meta = (
            f"{len(visible)} of {len(group.commands)} commands"
            if tokens
            else f"{len(group.commands)} commands"
        )
        self._set_sidebar(
            f"{group.name.upper()} COMMANDS",
            meta,
            f"Search {group.name} commands...",
        )
        if not visible:
            option_list.add_option(Option("No matching commands", id="none", disabled=True))
            self._clear_args_form("No command selected")
            self._set_detail_message(
                "No matching commands.\n\nTry a different search or press Esc to clear it."
            )
            return
        options: list[Option] = []
        for index, command in enumerate(visible):
            label = Text()
            label.append(" ".join(command.path), style="bold #f4f7ff")
            options.append(Option(label, id=str(index)))
        option_list.add_options(options)
        option_list.highlighted = 0
        self._select_command(visible[0])

    def _select_command(self, command: MenuCommand) -> None:
        changed = self._selected != command
        self._selected = command
        self._update_detail(command)
        if changed:
            form = self.query_one("#args-form", ArgumentForm)
            if command.params:
                form.set_params(command.params)
            else:
                form.set_params(
                    (),
                    message="No parameters required. Press Ctrl+R to run.",
                )
        self.call_after_refresh(self._update_preview)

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
            default_text = param.default_text
            status = "optional"
            if default_text is not None:
                status += f" · default: {default_text}"
            text.append(f"{status}\n", style="#7c89a8")
        if param.help_text:
            text.append(f"    {param.help_text}\n", style="#9aa7c7")
        return text

    def _update_detail(self, command: MenuCommand) -> None:
        detail = self.query_one("#command-detail", DetailCanvas)
        scroll = self.query_one("#main-scroll", VerticalScroll)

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
            "Press Enter on a command to focus fields; Tab moves between fields, "
            "Space toggles flags, Enter runs from a value field, and Ctrl+R runs "
            "from anywhere. Esc returns to groups.",
            style="#8794b5",
        )
        detail.set_content(text)
        scroll.scroll_home(animate=False)

    def _collect_form_args(self, *, require_all: bool) -> tuple[list[str], str | None]:
        if self._selected is None:
            return [], None
        form = self.query_one("#args-form", ArgumentForm)
        values = form.values()
        argv: list[str] = []
        for param in self._selected.params:
            raw = values.get(param.name)
            if param.is_flag:
                if bool(raw):
                    argv.append(param.primary_flag)
                continue
            text = str(raw or "").strip()
            if not text:
                if require_all and param.required:
                    return [], f"Missing required parameter: {param.display_name}"
                continue
            try:
                tokens = shlex.split(text)
            except ValueError as exc:
                return [], f"Invalid arguments for {param.display_name}: {exc}"
            if not tokens:
                if require_all and param.required:
                    return [], f"Missing required parameter: {param.display_name}"
                continue
            if param.is_option:
                if param.multiple:
                    for token in tokens:
                        argv.extend([param.primary_flag, token])
                else:
                    if len(tokens) != 1:
                        return [], (
                            f"Invalid arguments for {param.display_name}: expected one value; "
                            "quote values containing spaces."
                        )
                    argv.extend([param.primary_flag, tokens[0]])
            else:
                if param.nargs != -1 and len(tokens) != 1:
                    return [], (
                        f"Invalid arguments for {param.display_name}: expected one value; "
                        "quote values containing spaces."
                    )
                argv.extend(tokens)
        return argv, None

    def _current_command_line(self) -> str | None:
        if self._selected is None:
            return None
        args, _error = self._collect_form_args(require_all=False)
        return shlex.join(["heybe", self._selected.group, *self._selected.path, *args])

    def _update_preview(self) -> None:
        preview = self.query_one("#command-preview", Static)
        if self._selected is None:
            preview.update("")
            return
        args, error = self._collect_form_args(require_all=False)
        if error:
            preview.update(Text(error, style="bold #ff8e8e"))
            return
        command_line = shlex.join(["heybe", self._selected.group, *self._selected.path, *args])
        preview.update(
            Text.assemble(("preview  ", "bold #6f7da6"), (f"$ {command_line}", "#aeb9d6"))
        )

    def _group_for_option(self, option_id: str | None) -> MenuGroup | None:
        if option_id is None or not option_id.startswith("g"):
            return None
        suffix = option_id[1:]
        if not suffix.isdigit():
            return None
        index = int(suffix)
        if 0 <= index < len(self._visible_groups):
            return self._visible_groups[index]
        return None

    def _command_for_option(self, option_id: str | None) -> MenuCommand | None:
        if option_id is None or not option_id.isdigit():
            return None
        index = int(option_id)
        if 0 <= index < len(self._visible_commands):
            return self._visible_commands[index]
        return None

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if self._view == "groups":
            group = self._group_for_option(event.option.id)
            if group is not None:
                self._update_group_detail(group)
            return
        command = self._command_for_option(event.option.id)
        if command is not None:
            self._select_command(command)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if self._view == "groups":
            group = self._group_for_option(event.option.id)
            if group is not None:
                self._enter_group(group)
            return
        command = self._command_for_option(event.option.id)
        if command is None:
            return
        self._select_command(command)
        if command.params:
            self.call_after_refresh(self.query_one("#args-form", ArgumentForm).focus_first_field)
        else:
            self.call_after_refresh(self.action_run_selected)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search":
            if self._view == "groups":
                self._apply_group_filter(event.value)
            else:
                self._apply_command_filter(event.value)
        elif event.input.id and event.input.id.startswith("field-"):
            self._update_preview()

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if event.checkbox.id and event.checkbox.id.startswith("field-"):
            self._update_preview()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search":
            self.query_one("#command-list", OptionList).focus()
        elif event.input.id and event.input.id.startswith("field-"):
            self.action_run_selected()

    def action_focus_search(self) -> None:
        search = self.query_one("#search", Input)
        search.focus()
        search.cursor_position = len(search.value)

    def action_go_back(self) -> None:
        search = self.query_one("#search", Input)
        command_list = self.query_one("#command-list", OptionList)
        focused_id = self.focused.id if self.focused is not None else None
        focused_in_form = focused_id is not None and focused_id.startswith("field-")
        if self._view == "commands":
            if search.value and not focused_in_form:
                search.value = ""
                self._apply_command_filter("")
                command_list.focus()
                return
            if self.focused is command_list and not search.value:
                self._show_groups()
                return
            command_list.focus()
            return
        if search.value:
            search.value = ""
            self._apply_group_filter("")
        command_list.focus()

    def action_run_selected(self) -> None:
        if self._selected is None:
            return
        args, error = self._collect_form_args(require_all=True)
        if error:
            self.query_one("#command-preview", Static).update(Text(error, style="bold #ff8e8e"))
            return
        self.exit(result=[*self._selected.full_path, *args])

    def _copy_selection(self) -> bool:
        selected = self.screen.get_selected_text()
        if not selected:
            return False
        self.copy_to_clipboard(selected)
        self.notify("Copied selected text.")
        return True

    def action_copy(self) -> None:
        if self._copy_selection():
            return
        command_line = self._current_command_line()
        if command_line is None:
            self.notify("Select text to copy.")
            return
        self.copy_to_clipboard(command_line)
        self.notify("Copied command line.")

    def action_copy_or_cancel(self) -> None:
        if self._copy_selection():
            return
        self.exit(None)


def run_tui(root_app: Any) -> list[str] | None:
    """Launch the TUI and return selected CLI arguments, or None when cancelled."""

    return HeybeTUI(root_app).run()
