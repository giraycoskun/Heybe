"""Tests for interactive TUI behavior and non-interactive safeguards."""

from __future__ import annotations

import asyncio
import json

from rich.text import Text
from textual.containers import VerticalScroll
from textual.content import Content
from textual.widgets import Input, OptionList, Static

from heybe.cli import app
from heybe.core.registry import module_specs
from heybe.ui import tui as tui_module
from heybe.ui.ascii_logo import compose_logo_canvas, logo_ascii_text
from heybe.ui.menu import collect_commands
from heybe.ui.tui import DetailCanvas, HeybeTUI


def _static_plain(widget: Static) -> str:
    rendered = widget.render()
    assert isinstance(rendered, (Text, Content))
    return rendered.plain


def _visible_screen_text(tui: HeybeTUI) -> str:
    strips = tui.screen._compositor.render_strips(tui.size)
    return "\n".join(strip.text.rstrip() for strip in strips)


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


def test_tui_detail_scrolls_long_command_at_narrow_terminal():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            search = tui.query_one("#search", Input)
            search.value = "scripts add"
            await pilot.pause()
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


def test_tui_searches_navigates_and_previews_arguments():
    async def scenario():
        tui = HeybeTUI(app)
        async with tui.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            assert len(tui.commands) >= 40
            assert len(tui.visible_commands) == len(tui.commands)
            first = tui.visible_commands[0]
            second = tui.visible_commands[1]
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == first.full_path
            options = tui.query_one("#command-list", OptionList)
            assert options.option_count == len(tui.commands)
            assert tui.focused is options

            canvas = tui.query_one("#command-detail", DetailCanvas)
            rendered = canvas.render().plain
            assert "%" in rendered and "@" in rendered
            assert f"{first.group} / {' '.join(first.path)}" in rendered

            await pilot.press("down")
            await pilot.pause()
            assert tui.selected_command is not None
            assert tui.selected_command.full_path == second.full_path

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
            search = tui.query_one("#search", Input)
            search.value = "subtitles extract"
            await pilot.pause()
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
            search = tui.query_one("#search", Input)
            search.value = "config set"
            await pilot.pause()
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
            arg_input.value = "old"
            await pilot.pause()

            await pilot.press("/")
            await pilot.pause()
            search = tui.query_one("#search", Input)
            assert tui.focused is search
            search.value = "zzzz-no-such-command"
            await pilot.pause()
            assert tui.visible_commands == []
            assert tui.selected_command is None
            assert arg_input.disabled
            assert arg_input.value == ""
            canvas = tui.query_one("#command-detail", DetailCanvas)
            assert "No matching commands" in canvas.render().plain

            await pilot.press("enter")
            await pilot.pause()
            assert tui.focused is not None
            assert tui.focused.id == "command-list"
            assert search.value == "zzzz-no-such-command"

            await pilot.press("escape")
            await pilot.pause()
            assert search.value == ""
            assert len(tui.visible_commands) == len(tui.commands)
            assert not arg_input.disabled
            assert tui.selected_command is not None
            assert tui.selected_command == tui.visible_commands[0]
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
