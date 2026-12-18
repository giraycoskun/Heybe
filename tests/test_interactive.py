"""Tests for interactive TUI behavior and non-interactive safeguards."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from rich.text import Text
from textual.containers import VerticalScroll
from textual.content import Content
from textual.geometry import Offset
from textual.selection import Selection
from textual.widgets import Input, OptionList, Static

from heybe.cli import app
from heybe.core.registry import module_specs
from heybe.ui import tui as tui_module
from heybe.ui.ascii_logo import compose_logo_canvas, compose_overlay_canvas, logo_ascii_text
from heybe.ui.menu import collect_commands, collect_groups
from heybe.ui.tui import DetailCanvas, HeybeTUI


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

            scroll = tui.query_one("#detail-scroll", VerticalScroll)
            canvas = tui.query_one("#command-detail", DetailCanvas)
            rendered = canvas.render()
            lines = rendered.plain.splitlines()
            assert len(lines) == canvas.size.height
            assert all(len(line) <= canvas.size.width for line in lines)
            assert canvas.size.width <= scroll.scrollable_content_region.width
            assert scroll.max_scroll_y > 0
            assert "--force" in rendered.plain
            assert "Press Enter on a command to" in rendered.plain

            top_screen = _visible_screen_text(tui)
            assert "scripts / add" in top_screen
            assert "Press Enter on a command to" not in top_screen

            scroll.scroll_end(animate=False)
            await pilot.pause()
            assert scroll.scroll_offset.y == scroll.max_scroll_y
            assert canvas.region.bottom <= scroll.region.bottom
            bottom_screen = _visible_screen_text(tui)
            assert "Press Enter on a command to" in bottom_screen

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
            arg_input = tui.query_one("#arg-input", Input)
            assert tui.focused is arg_input

            arg_input.value = "16"
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            assert arg_input.value == "16"

            await pilot.press("enter")
            await pilot.pause()
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == first.full_path
            assert tui.focused is arg_input
            assert arg_input.value == "16"

            await pilot.press("escape")
            await pilot.pause()
            await pilot.press("down")
            await pilot.pause()
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == second.full_path
            assert arg_input.value == ""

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
            arg_input = tui.query_one("#arg-input", Input)
            assert arg_input.disabled
            canvas = tui.query_one("#command-detail", DetailCanvas)
            group_text = canvas.render().plain
            assert "command group" in group_text
            assert "dev" in group_text
            assert "Generate secrets" in group_text

            await _enter_group(tui, pilot, "dev")
            detail = canvas.render().plain
            assert "optional · default: 32" in detail
            await pilot.press("down")
            await pilot.pause()
            assert "optional · default: 1" in canvas.render().plain

            await _filter_commands(tui, pilot, "json format")
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == ("dev", "json")
            detail = canvas.render().plain
            assert "optional · default: 2" in detail
            assert "optional · default: false" in detail

            await pilot.press("escape")
            await pilot.pause()
            assert tui.view == "commands"
            assert tui.query_one("#search", Input).value == ""
            await pilot.press("escape")
            await pilot.pause()
            assert tui.view == "groups"
            assert tui.selected_command is None
            assert arg_input.disabled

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

            arg_input = tui.query_one("#arg-input", Input)
            assert "INPUT" in arg_input.placeholder
            assert "--stream" in arg_input.placeholder

            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is arg_input

            arg_input.value = "video.mov --stream 2"
            await pilot.pause()
            preview = _static_plain(tui.query_one("#command-preview", Static))
            assert "heybe media subtitles extract video.mov --stream 2" in preview

            arg_input.value = '"unclosed'
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            error_preview = _static_plain(tui.query_one("#command-preview", Static))
            assert "Invalid arguments" in error_preview

        return tui.return_value

    assert asyncio.run(scenario()) is None


def test_tui_returns_selected_command_arguments():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "media")
            await _filter_commands(tui, pilot, "subtitles extract")
            arg_input = tui.query_one("#arg-input", Input)
            arg_input.focus()
            arg_input.value = "video.mov --stream 2"
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
        return tui.return_value

    result = asyncio.run(scenario())
    assert result == ["media", "subtitles", "extract", "video.mov", "--stream", "2"]


def test_tui_returns_config_set_arguments():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            await _enter_group(tui, pilot, "config")
            await _filter_commands(tui, pilot, "set")
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == ("config", "set")
            arg_input = tui.query_one("#arg-input", Input)
            assert "KEY" in arg_input.placeholder
            assert "VALUE" in arg_input.placeholder

            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is arg_input
            arg_input.value = "music.library /tmp/music"
            await pilot.pause()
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
            arg_input = tui.query_one("#arg-input", Input)
            canvas = tui.query_one("#command-detail", DetailCanvas)

            await pilot.press("/")
            await pilot.pause()
            search = tui.query_one("#search", Input)
            assert tui.focused is search
            search.value = "zzzz-no-such-group"
            await pilot.pause()
            assert tui.view == "groups"
            assert tui.visible_groups == []
            assert arg_input.disabled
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
            assert not arg_input.disabled
            assert tui.selected_command is not None
            assert tui.selected_command == tui.visible_commands[0]

            arg_input.value = "old"
            await pilot.pause()
            await pilot.press("/")
            await pilot.pause()
            search.value = "zzzz-no-such-command"
            await pilot.pause()
            assert tui.visible_commands == []
            assert tui.selected_command is None
            assert arg_input.disabled
            assert arg_input.value == ""
            assert "No matching commands" in canvas.render().plain

            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            assert search.value == "zzzz-no-such-command"
            await pilot.press("escape")
            await pilot.pause()
            assert search.value == ""
            assert len(tui.visible_commands) == len(tui.current_group.commands)
            assert not arg_input.disabled
            assert tui.selected_command == tui.visible_commands[0]
            assert tui.focused is not None
            assert tui.focused.id == "command-list"

            await pilot.press("escape")
            await pilot.pause()
            assert tui.view == "groups"
            assert tui.current_group is None
            assert tui.selected_command is None
            assert len(tui.visible_groups) == len(tui.groups)
            assert arg_input.disabled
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
