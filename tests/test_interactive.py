"""Tests for interactive menu behavior and non-interactive safeguards."""

from __future__ import annotations

from collections.abc import Sequence

from heybe.cli import app
from heybe.ui.menu import (
    MenuCommand,
    MenuParam,
    choose_command,
    collect_commands,
    format_arguments,
    group_choices,
)


class FakeMenuIO:
    def __init__(self, selects: list[str | None], texts: list[str | None] | None = None):
        self.selects = list(selects)
        self.texts = list(texts or [])
        self.select_messages: list[str] = []
        self.text_messages: list[str] = []

    def select(
        self,
        message: str,
        choices: Sequence[tuple[str, str]],
        *,
        default: str | None = None,
    ) -> str | None:
        self.select_messages.append(message)
        assert any(value == "dummy" for _, value in choices) is False
        return self.selects.pop(0)

    def text(self, message: str, default: str = "") -> str | None:
        self.text_messages.append(message)
        return self.texts.pop(0)


def test_collect_commands_shares_typer_tree_metadata():
    tree = collect_commands(app)
    assert {value for _, value in group_choices()} == {
        "dev",
        "media",
        "music",
        "files",
        "system",
        "notify",
        "scripts",
        "jobs",
        "tools",
        "config",
    }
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


def test_choose_command_and_required_parameter_prompts():
    io = FakeMenuIO(["dev", "timestamp"], [])
    assert choose_command(app, io) == ["dev", "timestamp"]
    assert io.select_messages == ["What would you like to do?", "Select a dev command:"]

    io2 = FakeMenuIO(["media", "subtitles extract"], ["video.mov", "2"])
    argv = choose_command(app, io2)
    assert argv == ["media", "subtitles", "extract", "video.mov", "--stream", "2"]
    assert any("INPUT" in message for message in io2.text_messages)
    assert any("--stream" in message for message in io2.text_messages)

    io3 = FakeMenuIO(["dev", "base64"], ["encode"])
    assert choose_command(app, io3) == ["dev", "base64", "encode"]


def test_choose_command_cancellation_and_reprompt():
    assert choose_command(app, FakeMenuIO(["__exit__"])) is None
    assert choose_command(app, FakeMenuIO([None])) is None
    assert choose_command(app, FakeMenuIO(["dev", "__exit__"])) is None
    io = FakeMenuIO(["dev", "secret"], [])
    assert choose_command(app, io) == ["dev", "secret"]

    io2 = FakeMenuIO(["dev", "base64"], ["", "encode"])
    assert choose_command(app, io2) == ["dev", "base64", "encode"]
    assert any("required" in message for message in io2.text_messages)

    io3 = FakeMenuIO(["dev", "base64"], [None])
    assert choose_command(app, io3) is None


def test_format_arguments_handles_options_and_flags():
    command = MenuCommand(
        group="dev",
        path=("secret",),
        summary="secret",
        params=(
            MenuParam("bytes_count", ("--bytes", "-b"), False, False, True, "bytes", None),
            MenuParam("flag", ("--flag",), False, True, True, None, None),
            MenuParam("name", ("name",), True, False, False, None, "NAME"),
        ),
    )
    argv = format_arguments(
        command,
        {"bytes_count": "16", "flag": "true", "name": "value"},
    )
    assert argv == ["secret", "--bytes", "16", "--flag", "value"]


def test_root_interactive_menu_dispatches_selected_command(invoke, monkeypatch):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)
    selections: list[object] = [
        ["dev", "timestamp"],
    ]

    def fake_choose(root_app):
        assert root_app is app
        return selections.pop(0)

    monkeypatch.setattr("heybe.cli.choose_command", fake_choose)
    result = invoke([])
    assert result.exit_code == 0
    assert "ISO 8601:" in result.stdout

    # Cancelling the menu exits cleanly without running a command.
    monkeypatch.setattr("heybe.cli.choose_command", lambda root_app: None)
    cancelled = invoke([])
    assert cancelled.exit_code == 0
    assert cancelled.stdout == ""


def test_interactive_mode_respects_no_input_and_json(invoke, monkeypatch):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)

    def must_not_run(root_app):
        raise AssertionError("menu should not be invoked")

    monkeypatch.setattr("heybe.cli.choose_command", must_not_run)
    no_input = invoke(["--no-input"])
    assert no_input.exit_code == 0
    from tests.helpers import strip_ansi

    assert "Usage: heybe" in strip_ansi(no_input.stdout)

    json_result = invoke(["--json"])
    assert json_result.exit_code == 0
    import json

    payload = json.loads(json_result.stdout)
    assert payload["name"] == "heybe"


def test_interactive_menu_keyboard_interrupt_exits_130(invoke, monkeypatch):
    monkeypatch.setattr("heybe.cli.is_interactive_terminal", lambda: True)

    def interrupt(root_app):
        raise KeyboardInterrupt

    monkeypatch.setattr("heybe.cli.choose_command", interrupt)
    result = invoke([])
    assert result.exit_code == 130
    assert "Cancelled" in result.stderr


def test_non_tty_is_not_interactive_under_runner():
    from heybe.ui.console import is_interactive_terminal

    assert is_interactive_terminal() is False
