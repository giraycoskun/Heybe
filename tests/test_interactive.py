"""Tests for interactive TUI behavior and non-interactive safeguards."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from rich.text import Text
from textual.containers import VerticalScroll
from textual.content import Content
from textual.css.query import NoMatches
from textual.geometry import Offset
from textual.selection import Selection
from textual.widgets import Checkbox, Input, OptionList, Static

from heybe.cli import app
from heybe.core.registry import module_specs
from heybe.ui import tui as tui_module
from heybe.ui.ascii_logo import compose_logo_canvas, compose_overlay_canvas, logo_ascii_text
from heybe.ui.menu import collect_commands, collect_groups
from heybe.ui.tui import ArgumentForm, DetailCanvas, HeybeTUI


def _static_plain(widget: Static) -> str:
    rendered = widget.render()
    assert isinstance(rendered, (Text, Content))
    return rendered.plain


def _visible_screen_text(tui: HeybeTUI) -> str:
    strips = tui.screen._compositor.render_strips(tui.size)
    return "\n".join(strip.text.rstrip() for strip in strips)


async def _enter_group(tui: HeybeTUI, pilot: Any, name: str) -> Input:
    search = tui.query_one("#search", Input)
    search.value = name
    await pilot.pause()
    assert tui.view == "groups"
    assert tui.visible_groups
    assert tui.visible_groups[0].name == name
    await pilot.press("enter")
    await pilot.pause()
    assert tui.view == "commands"
    assert tui.current_group is not None
    assert tui.current_group.name == name
    return search


async def _filter_commands(tui: HeybeTUI, pilot: Any, query: str) -> Input:
    search = tui.query_one("#search", Input)
    search.value = query
    await pilot.pause()
    return search


def _field(tui: HeybeTUI, name: str) -> Input | Checkbox:
    widget = tui.query_one(f"#field-{name}")
    assert isinstance(widget, (Input, Checkbox))
    return widget


def _form_message(tui: HeybeTUI) -> str:
    form = tui.query_one("#args-form", ArgumentForm)
    empty = form.query_one(".form-empty", Static)
    return _static_plain(empty)


def test_collect_commands_shares_typer_tree_metadata():
    tree = collect_commands(app)
    assert set(tree) == {spec.name for spec in module_specs()}
    dev = {command.path: command for command in tree["dev"]}
    assert ("timestamp",) in dev
    assert ("base64",) in dev
    assert dev[("timestamp",)].summary
    media = {command.path for command in tree["media"]}
    assert ("subtitles", "extract") in media
    extract = next(command for command in tree["media"] if command.path == ("subtitles", "extract"))
    required = [param.display_name for param in extract.params if param.required]
    assert "INPUT" in required
    assert "--stream" in required
    config_commands = {command.path for command in tree["config"]}
    assert ("set",) in config_commands
    assert ("unset",) in config_commands
    groups = collect_groups(app)
    assert [group.name for group in groups] == [spec.name for spec in module_specs()]
    assert all(group.summary for group in groups)
    assert sum(len(group.commands) for group in groups) >= 40


def test_ascii_logo_and_detail_canvas():
    logo = logo_ascii_text()
    assert logo.isascii()
    assert {"%", "@", "."} <= set(logo)
    assert len(logo.splitlines()) >= 12

    canvas = compose_logo_canvas(Text("hello world"), width=72, height=26)
    assert "hello world" in canvas.plain
    assert "%" in canvas.plain
    assert "@" in canvas.plain

    narrow = compose_logo_canvas(Text("hello world"), width=35, height=12)
    narrow_lines = narrow.plain.splitlines()
    assert len(narrow_lines) == 12
    assert all(len(line) == 35 for line in narrow_lines)
    assert "hello world" in narrow.plain

    overlay = compose_overlay_canvas(Text("hello world"), width=35, height=12)
    overlay_lines = overlay.plain.splitlines()
    assert len(overlay_lines) == 12
    assert all(len(line) == 35 for line in overlay_lines)
    assert "hello world" in overlay.plain
    assert "%" not in overlay.plain and "@" not in overlay.plain


def test_tui_detail_scrolls_long_command_at_narrow_terminal():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "scripts")
            await _filter_commands(tui, pilot, "add")
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == ("scripts", "add")

            scroll = tui.query_one("#main-scroll", VerticalScroll)
            canvas = tui.query_one("#command-detail", DetailCanvas)
            rendered = canvas.render()
            lines = rendered.plain.splitlines()
            assert len(lines) == canvas.size.height
            assert all(len(line) <= canvas.size.width for line in lines)
            assert canvas.size.width <= scroll.scrollable_content_region.width
            assert scroll.max_scroll_y > 0
            assert "--force" in rendered.plain
            assert "Press Enter on a command to" in rendered.plain
            assert isinstance(_field(tui, "force"), Checkbox)
            assert isinstance(_field(tui, "name"), Input)

            top_screen = _visible_screen_text(tui)
            assert "scripts / add" in top_screen
            assert "Press Enter on a command to" not in top_screen

            scroll.scroll_to(y=max(0, canvas.size.height - scroll.region.height), animate=False)
            await pilot.pause()
            assert "Press Enter on a command to" in _visible_screen_text(tui)

            scroll.scroll_end(animate=False)
            await pilot.pause()
            assert scroll.scroll_offset.y == scroll.max_scroll_y
            assert canvas.region.bottom <= scroll.region.bottom
            bottom_screen = _visible_screen_text(tui)
            assert "--force" in bottom_screen

    asyncio.run(scenario())


def test_tui_preserves_arguments_when_reselecting_same_command():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "dev")
            first = tui.visible_commands[0]
            second = tui.visible_commands[1]
            await pilot.press("enter")
            await pilot.pause()
            bytes_field = _field(tui, "bytes_count")
            assert isinstance(bytes_field, Input)
            assert tui.focused is bytes_field

            bytes_field.value = "16"
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            assert bytes_field.value == "16"

            await pilot.press("enter")
            await pilot.pause()
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == first.full_path
            assert tui.focused is bytes_field
            assert bytes_field.value == "16"

            await pilot.press("escape")
            await pilot.pause()
            await pilot.press("down")
            await pilot.pause()
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == second.full_path
            count_field = _field(tui, "count")
            assert isinstance(count_field, Input)
            assert count_field.value == ""
            with pytest.raises(NoMatches):
                tui.query_one("#field-bytes_count")

    asyncio.run(scenario())


def test_tui_ctrl_c_cancels_without_selection():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+c")
            await pilot.pause()
        return tui.return_value

    assert asyncio.run(scenario()) is None


def test_tui_groups_and_parameter_defaults():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            assert tui.view == "groups"
            assert [group.name for group in tui.visible_groups] == [
                spec.name for spec in module_specs()
            ]
            assert tui.visible_commands == []
            assert tui.selected_command is None
            assert "Open a group" in _form_message(tui)
            canvas = tui.query_one("#command-detail", DetailCanvas)
            group_text = canvas.render().plain
            assert "command group" in group_text
            assert "dev" in group_text
            assert "Generate secrets" in group_text

            await _enter_group(tui, pilot, "dev")
            detail = canvas.render().plain
            assert "optional · default: 32" in detail
            bytes_field = _field(tui, "bytes_count")
            assert isinstance(bytes_field, Input)
            assert "default: 32" in bytes_field.placeholder
            await pilot.press("down")
            await pilot.pause()
            assert "optional · default: 1" in canvas.render().plain
            count_field = _field(tui, "count")
            assert isinstance(count_field, Input)
            assert "default: 1" in count_field.placeholder

            await _filter_commands(tui, pilot, "json format")
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == ("dev", "json")
            detail = canvas.render().plain
            assert "optional · default: 2" in detail
            assert "optional · default: false" in detail
            assert isinstance(_field(tui, "subcommand"), Input)
            assert isinstance(_field(tui, "source"), Input)
            assert isinstance(_field(tui, "indent"), Input)
            sort_keys = _field(tui, "sort_keys")
            assert isinstance(sort_keys, Checkbox)
            assert sort_keys.value is False

            await pilot.press("escape")
            await pilot.pause()
            assert tui.view == "commands"
            assert tui.query_one("#search", Input).value == ""
            await pilot.press("escape")
            await pilot.pause()
            assert tui.view == "groups"
            assert tui.selected_command is None
            assert "Open a group" in _form_message(tui)

    asyncio.run(scenario())


def test_tui_copies_selection_and_command_preview():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "dev")
            detail = tui.query_one("#command-detail", DetailCanvas)
            tui.screen.selections = {detail: Selection(Offset(1, 1), Offset(13, 1))}
            await pilot.pause()
            assert tui.screen.get_selected_text() == "dev / secret"
            tui.screen.selections = {}
            await pilot.pause()

            preview = tui.query_one("#command-preview", Static)
            await pilot.mouse_down(preview, offset=(0, 0))
            await pilot.mouse_up(preview, offset=(7, 0))
            await pilot.pause()
            selected = tui.screen.get_selected_text()
            assert selected is not None
            assert selected.strip() == "preview"

            await pilot.press("ctrl+c")
            await pilot.pause()
            assert tui.clipboard == selected
            assert tui.is_running

            tui.screen.selections = {}
            await pilot.pause()
            await pilot.press("ctrl+y")
            await pilot.pause()
            assert tui.clipboard == "heybe dev secret"
            assert tui.is_running

    asyncio.run(scenario())


def test_tui_searches_navigates_and_previews_arguments():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            assert len(tui.commands) >= 40
            assert tui.view == "groups"
            assert len(tui.visible_groups) == len(tui.groups)
            assert tui.visible_commands == []
            assert tui.selected_command is None
            options = tui.query_one("#command-list", OptionList)
            assert options.option_count == len(tui.groups)
            assert tui.focused is options

            canvas = tui.query_one("#command-detail", DetailCanvas)
            first_group = tui.visible_groups[0]
            second_group = tui.visible_groups[1]
            rendered = canvas.render().plain
            assert "%" in rendered and "@" in rendered
            assert f"{first_group.name} / command group" in rendered

            await pilot.press("down")
            await pilot.pause()
            assert f"{second_group.name} / command group" in canvas.render().plain

            await pilot.press("enter")
            await pilot.pause()
            assert tui.view == "commands"
            assert tui.current_group is not None
            assert tui.current_group.name == second_group.name
            first_command = tui.visible_commands[0]
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == first_command.full_path
            assert options.option_count == len(second_group.commands)
            assert f"{first_command.group} / {' '.join(first_command.path)}" in (
                canvas.render().plain
            )

            await pilot.press("ctrl+f")
            await pilot.pause()
            search = tui.query_one("#search", Input)
            assert tui.focused is search
            await pilot.press(*list("extract"))
            await pilot.pause()
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == ("media", "subtitles", "extract")

            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            await pilot.press("enter")
            await pilot.pause()
            inputs_field = _field(tui, "inputs")
            stream_field = _field(tui, "stream")
            format_field = _field(tui, "output_format")
            overwrite_field = _field(tui, "overwrite")
            notify_field = _field(tui, "notify")
            assert isinstance(inputs_field, Input)
            assert isinstance(stream_field, Input)
            assert isinstance(format_field, Input)
            assert isinstance(overwrite_field, Checkbox)
            assert isinstance(notify_field, Checkbox)
            assert tui.focused is inputs_field
            assert "Required" in stream_field.placeholder
            assert "default: srt" in format_field.placeholder
            assert overwrite_field.value is False

            inputs_field.value = "video.mov"
            stream_field.value = "2"
            await pilot.pause()
            overwrite_field.toggle()
            await pilot.pause()
            preview = _static_plain(tui.query_one("#command-preview", Static))
            assert "heybe media subtitles extract video.mov --stream 2 --overwrite" in preview

            inputs_field.value = '"unclosed'
            await pilot.pause()
            error_preview = _static_plain(tui.query_one("#command-preview", Static))
            assert "Invalid arguments" in error_preview
            await pilot.press("enter")
            await pilot.pause()
            assert tui.is_running

        return tui.return_value

    assert asyncio.run(scenario()) is None


def test_tui_returns_selected_command_arguments():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "media")
            await _filter_commands(tui, pilot, "subtitles extract")
            inputs_field = _field(tui, "inputs")
            stream_field = _field(tui, "stream")
            assert isinstance(inputs_field, Input)
            assert isinstance(stream_field, Input)
            stream_field.focus()
            inputs_field.value = "video.mov"
            stream_field.value = "2"
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
        return tui.return_value

    result = asyncio.run(scenario())
    assert result == ["media", "subtitles", "extract", "video.mov", "--stream", "2"]


def test_tui_builds_checkbox_and_repeatable_option_arguments():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "scripts")
            await _filter_commands(tui, pilot, "add")
            name_field = _field(tui, "name")
            path_field = _field(tui, "path")
            env_field = _field(tui, "env")
            timeout_field = _field(tui, "timeout")
            force_field = _field(tui, "force")
            assert isinstance(name_field, Input)
            assert isinstance(path_field, Input)
            assert isinstance(env_field, Input)
            assert isinstance(timeout_field, Input)
            assert isinstance(force_field, Checkbox)
            form = tui.query_one("#args-form", ArgumentForm)
            label_parts: list[str] = []
            for widget in form.query(".field-label"):
                assert isinstance(widget, Static)
                label_parts.append(_static_plain(widget))
            labels = "\n".join(label_parts)
            assert "--env  ENV  optional · default: none · multiple values" in labels

            name_field.value = "greet"
            path_field.value = "/tmp/greet.py"
            env_field.value = "A=1 B=2"
            timeout_field.value = "60"
            force_field.value = True
            await pilot.pause()
            preview = _static_plain(tui.query_one("#command-preview", Static))
            assert "heybe scripts add greet /tmp/greet.py" in preview
            assert "--env A=1 --env B=2" in preview
            assert "--timeout 60 --force" in preview

            timeout_field.focus()
            await pilot.press("enter")
            await pilot.pause()
        return tui.return_value

    assert asyncio.run(scenario()) == [
        "scripts",
        "add",
        "greet",
        "/tmp/greet.py",
        "--env",
        "A=1",
        "--env",
        "B=2",
        "--timeout",
        "60",
        "--force",
    ]


def test_tui_flag_checkboxes_toggle_with_keyboard_and_fields_tab():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "scripts")
            await _filter_commands(tui, pilot, "add")
            await pilot.press("enter")
            await pilot.pause()

            fields: list[Input | Checkbox] = [
                _field(tui, "name"),
                _field(tui, "path"),
                _field(tui, "description"),
                _field(tui, "interpreter"),
                _field(tui, "working_dir"),
                _field(tui, "env"),
                _field(tui, "timeout"),
                _field(tui, "force"),
            ]
            assert all(isinstance(field, (Input, Checkbox)) for field in fields)
            assert tui.focused is fields[0]
            for field in fields[1:]:
                await pilot.press("tab")
                await pilot.pause()
                assert tui.focused is field

            force_field = fields[-1]
            assert isinstance(force_field, Checkbox)
            assert force_field.value is False
            await pilot.press("space")
            await pilot.pause()
            assert force_field.value is True
            preview = _static_plain(tui.query_one("#command-preview", Static))
            assert preview.endswith("--force")

            await pilot.press("space")
            await pilot.pause()
            assert force_field.value is False
            preview = _static_plain(tui.query_one("#command-preview", Static))
            assert "--force" not in preview

    asyncio.run(scenario())


def test_tui_runs_no_parameter_command_immediately():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "dev")
            await _filter_commands(tui, pilot, "timestamp")
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == ("dev", "timestamp")
            assert "No parameters required" in _form_message(tui)

            await pilot.press("enter")
            await pilot.pause()
        return tui.return_value

    assert asyncio.run(scenario()) == ["dev", "timestamp"]


def test_tui_returns_config_set_arguments():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "config")
            await _filter_commands(tui, pilot, "set")
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == ("config", "set")
            key_field = _field(tui, "key")
            value_field = _field(tui, "value")
            assert isinstance(key_field, Input)
            assert isinstance(value_field, Input)
            assert "Required" in key_field.placeholder
            assert "Required" in value_field.placeholder

            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is key_field
            await pilot.press("enter")
            await pilot.pause()
            error_preview = _static_plain(tui.query_one("#command-preview", Static))
            assert "Missing required parameter: KEY" in error_preview
            assert tui.is_running

            key_field.value = "music.library"
            value_field.value = "/tmp/music"
            await pilot.pause()
            value_field.focus()
            await pilot.press("enter")
            await pilot.pause()
        return tui.return_value

    assert asyncio.run(scenario()) == [
        "config",
        "set",
        "music.library",
        "/tmp/music",
    ]


def test_tui_empty_search_and_back_to_commands():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            canvas = tui.query_one("#command-detail", DetailCanvas)

            await pilot.press("/")
            await pilot.pause()
            search = tui.query_one("#search", Input)
            assert tui.focused is search
            search.value = "zzzz-no-such-group"
            await pilot.pause()
            assert tui.view == "groups"
            assert tui.visible_groups == []
            assert "No group selected" in _form_message(tui)
            assert "No matching groups" in canvas.render().plain

            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            await pilot.press("escape")
            await pilot.pause()
            assert search.value == ""
            assert len(tui.visible_groups) == len(tui.groups)
            assert tui.focused is not None
            assert tui.focused.id == "command-list"

            await pilot.press("enter")
            await pilot.pause()
            assert tui.view == "commands"
            assert tui.current_group is not None
            assert tui.current_group.name == "dev"
            assert tui.selected_command is not None
            assert tui.selected_command == tui.visible_commands[0]
            bytes_field = _field(tui, "bytes_count")
            assert isinstance(bytes_field, Input)
            bytes_field.value = "old"
            await pilot.pause()

            await pilot.press("/")
            await pilot.pause()
            search.value = "zzzz-no-such-command"
            await pilot.pause()
            assert tui.visible_commands == []
            assert tui.selected_command is None
            assert "No command selected" in _form_message(tui)
            assert "No matching commands" in canvas.render().plain
            with pytest.raises(NoMatches):
                tui.query_one("#field-bytes_count")

            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            assert search.value == "zzzz-no-such-command"
            await pilot.press("escape")
            await pilot.pause()
            assert search.value == ""
            assert len(tui.visible_commands) == len(tui.current_group.commands)
            assert tui.selected_command == tui.visible_commands[0]
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            restored = _field(tui, "bytes_count")
            assert isinstance(restored, Input)
            assert restored.value == ""

            await pilot.press("escape")
            await pilot.pause()
            assert tui.view == "groups"
            assert tui.current_group is None
            assert tui.selected_command is None
            assert len(tui.visible_groups) == len(tui.groups)
            assert "Open a group" in _form_message(tui)
            assert tui.focused is not None
            assert tui.focused.id == "command-list"

    asyncio.run(scenario())


def test_root_interactive_tui_dispatches_selected_command(invoke, monkeypatch):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)
    selections: list[list[str] | None] = [["dev", "timestamp"]]

    def fake_run_tui(root_app):
        assert root_app is app
        return selections.pop(0)

    monkeypatch.setattr(tui_module, "run_tui", fake_run_tui)
    result = invoke([])
    assert result.exit_code == 0, result.stderr
    assert "ISO 8601:" in result.stdout

    monkeypatch.setattr(tui_module, "run_tui", lambda root_app: None)
    cancelled = invoke([])
    assert cancelled.exit_code == 130
    assert cancelled.stdout == ""
    assert "Cancelled" in cancelled.stderr


def test_tui_command_rejects_non_interactive_and_flags(invoke, monkeypatch):
    non_tty = invoke(["tui"])
    assert non_tty.exit_code == 2
    assert "interactive terminal" in non_tty.stderr

    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)
    no_input = invoke(["tui", "--no-input"])
    assert no_input.exit_code == 2
    assert "--no-input" in no_input.stderr

    json_result = invoke(["tui", "--json"])
    assert json_result.exit_code == 2
    assert "--json" in json_result.stderr


def test_tui_command_dispatches_selected_command(invoke, monkeypatch):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)
    monkeypatch.setattr(tui_module, "run_tui", lambda root_app: ["dev", "timestamp"])
    result = invoke(["tui"])
    assert result.exit_code == 0, result.stderr
    assert "ISO 8601:" in result.stdout

    monkeypatch.setattr(tui_module, "run_tui", lambda root_app: None)
    cancelled = invoke(["tui"])
    assert cancelled.exit_code == 130
    assert cancelled.stdout == ""
    assert "Cancelled" in cancelled.stderr


def test_tui_dispatch_preserves_launch_global_flags(invoke, monkeypatch, tmp_path):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)
    monkeypatch.setattr(tui_module, "run_tui", lambda root_app: ["config", "edit", "--json"])
    custom = tmp_path / "custom.toml"
    result = invoke(
        ["tui", "--dry-run", "--config", str(custom)],
        env={"EDITOR": "true"},
    )
    assert result.exit_code == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["dry_run"] is True
    assert payload["command"][0] == "true"
    assert payload["path"] == str(custom)


def test_tui_dispatch_propagates_nonzero_exit_code(invoke, monkeypatch):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)
    monkeypatch.setattr(
        tui_module,
        "run_tui",
        lambda root_app: ["files", "checksum", "/no/such/file", "--json"],
    )
    result = invoke(["tui"])
    assert result.exit_code == 1
    assert result.stdout == ""
    payload = json.loads(result.stderr)
    assert "does not exist" in payload["error"]["message"]


def test_interactive_mode_respects_no_input_and_json(invoke, monkeypatch):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)

    def must_not_run(root_app):
        raise AssertionError("TUI should not be invoked")

    monkeypatch.setattr(tui_module, "run_tui", must_not_run)
    no_input = invoke(["--no-input"])
    assert no_input.exit_code == 0
    from tests.helpers import strip_ansi

    assert "Usage: heybe" in strip_ansi(no_input.stdout)

    json_result = invoke(["--json"])
    assert json_result.exit_code == 0
    payload = json.loads(json_result.stdout)
    assert payload["name"] == "heybe"
    assert "tui" in {entry["name"] for entry in payload["commands"]}


def test_interactive_tui_keyboard_interrupt_exits_130(invoke, monkeypatch):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)

    def interrupt(root_app):
        raise KeyboardInterrupt

    monkeypatch.setattr(tui_module, "run_tui", interrupt)
    for args in ([], ["tui"]):
        result = invoke(args)
        assert result.exit_code == 130
        assert "Cancelled" in result.stderr


def test_non_tty_is_not_interactive_under_runner():
    from heybe.ui.console import is_interactive_terminal

    assert is_interactive_terminal() is False
