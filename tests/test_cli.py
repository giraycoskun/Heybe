"""Tests for the root CLI, global options, and non-interactive behavior."""

from __future__ import annotations

import json
import subprocess
import sys

from heybe import __version__
from tests.helpers import parse_json, strip_ansi


def test_version_flag(invoke):
    result = invoke(["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == f"heybe {__version__}"


def test_root_help_lists_global_options_and_groups(invoke):
    result = invoke(["--help"], color=True)
    assert result.exit_code == 0
    help_text = strip_ansi(result.stdout)
    for option in (
        "--version",
        "--verbose",
        "--quiet",
        "--json",
        "--no-color",
        "--no-input",
        "--dry-run",
        "--config",
        "--help",
    ):
        assert option in help_text
    for group in (
        "tui",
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
    ):
        assert group in help_text


def test_cli_help_shows_parameter_defaults(invoke):
    cases = [
        (["dev", "secret", "--help"], "[default: 32]"),
        (["media", "convert", "--help"], "Defaults to media.concurrency."),
        (["music", "create", "--help"], "Defaults to music.library."),
        (["music", "sync-device", "--help"], "Defaults to music.device_path."),
        (["scripts", "add", "--help"], "Defaults to scripts.default_timeout."),
        (["jobs", "logs", "--help"], "Defaults to latest."),
    ]
    for args, expected in cases:
        result = invoke(args)
        assert result.exit_code == 0, result.stderr
        normalized = " ".join(strip_ansi(result.stdout).replace("│", " ").split())
        assert expected in normalized


def test_no_arguments_without_tty_shows_help(invoke):
    result = invoke([])
    assert result.exit_code == 0
    assert "Usage: heybe" in strip_ansi(result.stdout)
    assert "Error:" not in result.stderr


def test_no_arguments_with_json_emits_machine_help(invoke):
    result = invoke(["--json"])
    assert result.exit_code == 0
    assert "\x1b[" not in result.stdout
    payload = parse_json(result)
    assert payload["name"] == "heybe"
    assert payload["version"] == __version__
    names = {entry["name"] for entry in payload["commands"]}
    assert {
        "tui",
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
    } <= names


def test_group_without_subcommand_shows_help_exit_zero(invoke):
    result = invoke(["jobs"])
    assert result.exit_code == 0
    assert "Usage: heybe jobs" in strip_ansi(result.stdout)


def test_unknown_subcommand_has_usage_exit_code(invoke):
    result = invoke(["dev", "does-not-exist"])
    assert result.exit_code == 2


def test_global_json_flag_works_before_group_after_group_and_after_command(invoke):
    outputs = []
    for args in (
        ["--json", "dev", "timestamp"],
        ["dev", "--json", "timestamp"],
        ["dev", "timestamp", "--json"],
    ):
        result = invoke(args)
        assert result.exit_code == 0, result.stderr
        assert "\x1b[" not in result.stdout
        payload = parse_json(result)
        assert isinstance(payload["unix"], int)
        assert payload["iso"].endswith("Z")
        outputs.append(payload)
    assert len(outputs) == 3


def test_json_error_goes_to_stderr_and_not_stdout(invoke):
    result = invoke(["--json", "files", "checksum", "/no/such/file"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "\x1b[" not in result.stderr
    payload = json.loads(result.stderr)
    assert "error" in payload
    assert "does not exist" in payload["error"]["message"]


def test_global_env_flags_override_defaults(invoke):
    result = invoke(["dev", "timestamp"], env={"HEYBE_JSON": "1"})
    assert result.exit_code == 0
    assert isinstance(parse_json(result)["unix"], int)

    quiet_result = invoke(["config", "init", "--quiet"], env={"HEYBE_QUIET": "true"})
    assert quiet_result.exit_code == 0
    assert "✓" not in quiet_result.stdout


def test_verbose_diagnostics_go_to_stderr(invoke, tmp_path):
    media_file = tmp_path / "video.mov"
    media_file.write_bytes(b"not media")
    result = invoke(
        ["--verbose", "media", "convert", str(media_file), "--format", "mp4", "--dry-run"]
    )
    assert result.exit_code == 0
    assert "Command:" in result.stderr


def test_no_color_and_json_have_no_ansi_even_with_color_enabled(invoke):
    result = invoke(["--json", "system", "memory"], color=True)
    assert result.exit_code == 0
    assert "\x1b[" not in result.stdout

    human = invoke(["--no-color", "system", "memory"], color=True)
    assert human.exit_code == 0
    assert "\x1b[" not in human.stdout
    assert "\x1b[" not in human.stderr


def test_config_option_after_command_overrides_config_path(invoke, tmp_path):
    custom = tmp_path / "custom-config.toml"
    result = invoke(["config", "path", "--config", str(custom), "--json"])
    assert result.exit_code == 0
    assert parse_json(result)["path"] == str(custom)


def test_quiet_suppresses_success_information(invoke, tmp_path):
    script = tmp_path / "quiet.py"
    script.write_text("print('quiet')\n", encoding="utf-8")
    result = invoke(["scripts", "add", "quiet", str(script), "--quiet"])
    assert result.exit_code == 0
    assert result.stdout.strip() == ""


def test_output_progress_is_silent_when_disabled():
    from heybe.ui.console import Output, _NullProgress

    for kwargs in (
        {"json_output": True},
        {"quiet": True},
        {"dry_run": True},
    ):
        output = Output(**kwargs)
        with output.progress("Working", total=3) as progress:
            assert isinstance(progress, _NullProgress)
            progress.set_total(5)
            progress.advance(2)
            progress.set_description("Still working")

    non_terminal = Output()
    with non_terminal.progress("Working", total=3) as progress:
        assert isinstance(progress, _NullProgress)
    with non_terminal.progress("Working", total=0) as progress:
        assert isinstance(progress, _NullProgress)


def test_output_progress_configures_rich_reporter(monkeypatch):
    import rich.progress as rich_progress

    from heybe.ui.console import Output

    class FakeConsole:
        is_terminal = True

    instances: list[FakeProgress] = []

    class FakeProgress:
        def __init__(self, *columns, **kwargs):
            self.columns = columns
            self.kwargs = kwargs
            self.added: tuple[str, int | None] | None = None
            self.updates: list[tuple[int, dict[str, object]]] = []
            instances.append(self)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def add_task(self, description, total):
            self.added = (description, total)
            return 7

        def update(self, task_id, **kwargs):
            self.updates.append((task_id, kwargs))

    monkeypatch.setattr(rich_progress, "Progress", FakeProgress)
    output = Output()
    output._stderr_console = FakeConsole()

    with output.progress("Hashing", total=None, transient=True, unit="bytes") as progress:
        progress.set_total(100)
        progress.advance(25)
        progress.advance(10, description="Next file")
        progress.set_description("Done")

    bytes_progress = instances[-1]
    assert bytes_progress.added == ("Hashing", None)
    assert bytes_progress.kwargs["transient"] is True
    assert bytes_progress.kwargs["redirect_stdout"] is False
    assert bytes_progress.kwargs["redirect_stderr"] is True
    assert any(
        isinstance(column, rich_progress.DownloadColumn) for column in bytes_progress.columns
    )
    assert any(
        isinstance(column, rich_progress.TransferSpeedColumn) for column in bytes_progress.columns
    )
    assert bytes_progress.updates == [
        (7, {"total": 100}),
        (7, {"advance": 25}),
        (7, {"advance": 10, "description": "Next file"}),
        (7, {"description": "Done"}),
    ]

    with output.progress("Syncing", total=2) as progress:
        progress.advance()
    items_progress = instances[-1]
    assert items_progress.added == ("Syncing", 2)
    assert items_progress.kwargs["transient"] is False
    assert any(
        isinstance(column, rich_progress.MofNCompleteColumn) for column in items_progress.columns
    )
    assert not any(
        isinstance(column, rich_progress.DownloadColumn) for column in items_progress.columns
    )
    assert items_progress.updates == [(7, {"advance": 1})]


def test_show_completion_generates_shell_script(invoke, tmp_path):
    bash_result = invoke(["--show-completion"], env={"SHELL": "/bin/bash"})
    assert bash_result.exit_code == 0
    assert "_heybe_completion" in bash_result.stdout
    assert "complete -o default -F _heybe_completion heybe" in bash_result.stdout

    zsh_result = invoke(["--show-completion"], env={"SHELL": "/bin/zsh"})
    assert zsh_result.exit_code == 0
    assert "#compdef heybe" in zsh_result.stdout
    assert "complete_zsh" in zsh_result.stdout

    override = invoke(["--show-completion"], env={"SHELL": "/bin/bash", "HEYBE_SHELL": "zsh"})
    assert "#compdef heybe" in override.stdout

    unsupported = invoke(["--show-completion"], env={"SHELL": "/usr/bin/fish"})
    assert unsupported.exit_code == 1
    assert "not supported" in unsupported.stderr

    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    install_bash = invoke(
        ["--install-completion"],
        env={"SHELL": "/bin/bash", "HOME": str(home)},
    )
    assert install_bash.exit_code == 0
    bash_script = home / ".bash_completions" / "heybe.sh"
    assert bash_script.exists()
    assert str(bash_script) in (home / ".bashrc").read_text()

    install_zsh = invoke(
        ["--install-completion"],
        env={"SHELL": "/bin/zsh", "HOME": str(home)},
    )
    assert install_zsh.exit_code == 0
    zsh_script = home / ".zfunc" / "_heybe"
    assert zsh_script.exists()
    assert "#compdef heybe" in zsh_script.read_text()
    assert "fpath+=~/.zfunc" in (home / ".zshrc").read_text()


def test_python_m_heybe_works():
    completed = subprocess.run(
        [sys.executable, "-m", "heybe", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0
    assert completed.stdout.strip() == f"heybe {__version__}"
