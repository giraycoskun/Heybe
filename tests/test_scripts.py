"""Tests for custom script registration and execution."""

from __future__ import annotations

import tomllib
from pathlib import Path

from heybe.modules.scripts import service as scripts_service
from tests.helpers import parse_json


def _write_script(path: Path, content: str, *, executable: bool = False) -> Path:
    path.write_text(content, encoding="utf-8")
    if executable:
        path.chmod(0o755)
    return path


def test_scripts_add_list_show_remove_lifecycle(invoke, app_paths, tmp_path):
    script = _write_script(
        tmp_path / "hello.py",
        "import sys\nprint('hello', ' '.join(sys.argv[1:]))\n",
    )
    added = invoke(
        [
            "scripts",
            "add",
            "hello",
            str(script),
            "--description",
            "Say hello",
            "--working-dir",
            str(tmp_path),
            "--env",
            "GREETING=Hi ${USER}",
            "--env",
            "API_TOKEN=supersecret",
            "--timeout",
            "42",
        ]
    )
    assert added.exit_code == 0
    assert "Registered script 'hello'" in added.stdout
    assert app_paths.scripts_file.exists()
    parsed = tomllib.loads(app_paths.scripts_file.read_text(encoding="utf-8"))
    assert parsed["scripts"]["hello"]["interpreter"] == "python3"
    assert parsed["scripts"]["hello"]["env"]["API_TOKEN"] == "supersecret"

    listed = invoke(["scripts", "list", "--json"])
    assert listed.exit_code == 0
    entries = parse_json(listed)["scripts"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["name"] == "hello"
    assert entry["description"] == "Say hello"
    assert entry["env"]["API_TOKEN"] == "***"
    assert "supersecret" not in listed.stdout
    assert entry["timeout"] == 42
    assert entry["working_directory"] == str(tmp_path)

    human_list = invoke(["scripts", "list"])
    assert "Registered scripts" in human_list.stdout

    shown = invoke(["scripts", "show", "hello", "--json"])
    assert shown.exit_code == 0
    assert parse_json(shown)["script"]["name"] == "hello"
    assert parse_json(shown)["script"]["env"]["API_TOKEN"] == "***"
    human_show = invoke(["scripts", "show", "hello"])
    assert human_show.exit_code == 0
    assert "Script: hello" in human_show.stdout

    removed = invoke(["scripts", "remove", "hello", "--json"])
    assert removed.exit_code == 0
    assert parse_json(removed)["removed"] == "hello"
    assert script.exists()
    assert script.read_text().startswith("import sys")
    assert parse_json(invoke(["scripts", "list", "--json"]))["scripts"] == []

    assert invoke(["scripts", "remove", "hello"]).exit_code == 1
    assert invoke(["scripts", "show", "hello"]).exit_code == 1


def test_scripts_add_validation_and_force(invoke, tmp_path):
    script = _write_script(tmp_path / "one.py", "print('one')\n")
    assert invoke(["scripts", "add", "bad name", str(script)]).exit_code == 2
    assert invoke(["scripts", "add", "one", str(tmp_path / "missing.py")]).exit_code == 1
    assert invoke(["scripts", "add", "one", str(tmp_path)]).exit_code == 2
    assert invoke(["scripts", "add", "one", str(script), "--env", "BAD"]).exit_code == 2
    assert invoke(["scripts", "add", "one", str(script), "--env", "1BAD=x"]).exit_code == 2
    assert invoke(["scripts", "add", "one", str(script), "--env", "OK=${1BAD}"]).exit_code == 2

    plain = _write_script(tmp_path / "notes.txt", "not executable")
    add_plain = invoke(["scripts", "add", "plain", str(plain)])
    assert add_plain.exit_code == 2
    assert "not executable" in add_plain.stderr
    with_interpreter = invoke(["scripts", "add", "plain", str(plain), "--interpreter", "sh"])
    assert with_interpreter.exit_code == 0

    assert invoke(["scripts", "add", "one", str(script)]).exit_code == 0
    assert invoke(["scripts", "add", "one", str(script)]).exit_code == 2
    assert (
        invoke(
            ["scripts", "add", "one", str(script), "--description", "replaced", "--force"]
        ).exit_code
        == 0
    )
    shown = parse_json(invoke(["scripts", "show", "one", "--json"]))["script"]
    assert shown["description"] == "replaced"


def test_scripts_add_remove_dry_run(invoke, app_paths, tmp_path):
    script = _write_script(tmp_path / "one.py", "print('one')\n")
    dry_add = invoke(["scripts", "add", "one", str(script), "--dry-run", "--json"])
    assert dry_add.exit_code == 0
    assert parse_json(dry_add)["dry_run"] is True
    assert not app_paths.scripts_file.exists()

    assert invoke(["scripts", "add", "one", str(script)]).exit_code == 0
    before = app_paths.scripts_file.read_text()
    dry_remove = invoke(["scripts", "remove", "one", "--dry-run", "--json"])
    assert dry_remove.exit_code == 0
    assert parse_json(dry_remove)["dry_run"] is True
    assert app_paths.scripts_file.read_text() == before


def test_scripts_run_python_script_with_args_env_and_cwd(invoke, make_executable, tmp_path):
    script = _write_script(
        tmp_path / "echo.py",
        "import json, os, sys\n"
        "print(json.dumps({'args': sys.argv[1:], 'cwd': os.getcwd(), 'greeting': os.environ.get('GREETING')}))\n",
    )
    cwd = tmp_path / "work"
    cwd.mkdir()
    assert (
        invoke(
            [
                "scripts",
                "add",
                "echo",
                str(script),
                "--env",
                "GREETING=Hi ${WHO}",
                "--working-dir",
                str(cwd),
            ]
        ).exit_code
        == 0
    )
    result = invoke(
        ["scripts", "run", "echo", "a b", "--", "--flag", "x;y"],
        env={"WHO": "World"},
    )
    assert result.exit_code == 0
    payload = parse_json(result)
    assert payload["args"] == ["a b", "--flag", "x;y"]
    assert payload["cwd"] == str(cwd)
    assert payload["greeting"] == "Hi World"

    missing_env = invoke(["scripts", "run", "echo"], env={"WHO": None})
    assert missing_env.exit_code == 2
    assert "WHO" in missing_env.stderr

    json_run = invoke(["scripts", "run", "echo", "one", "--json"], env={"WHO": "There"})
    assert json_run.exit_code == 0
    run_payload = parse_json(json_run)
    assert run_payload["script"] == "echo"
    assert run_payload["timeout"] == 300
    assert run_payload["env_keys"] == ["GREETING"]
    assert run_payload["exit_code"] == 0
    assert "Hello" not in run_payload["stdout"] or "There" in run_payload["stdout"]


def test_scripts_run_executable_and_bash_scripts(invoke, make_executable, tmp_path):
    direct = _write_script(
        tmp_path / "direct-tool",
        '#!/bin/sh\necho "direct:$*"\n',
        executable=True,
    )
    assert invoke(["scripts", "add", "direct", str(direct)]).exit_code == 0
    shown = parse_json(invoke(["scripts", "show", "direct", "--json"]))["script"]
    assert shown["interpreter"] is None
    direct_result = invoke(["scripts", "run", "direct", "x y"])
    assert direct_result.exit_code == 0
    assert direct_result.stdout.strip() == "direct:x y"

    bash_script = _write_script(tmp_path / "bash.sh", 'echo "bash:$1"\n')
    assert invoke(["scripts", "add", "bashy", str(bash_script)]).exit_code == 0
    bash_shown = parse_json(invoke(["scripts", "show", "bashy", "--json"]))["script"]
    assert bash_shown["interpreter"] == "bash"
    bash_result = invoke(["scripts", "run", "bashy", "hello"])
    assert bash_result.exit_code == 0
    assert bash_result.stdout.strip() == "bash:hello"


def test_scripts_run_dry_run_timeout_and_failure(invoke, tmp_path):
    marker = tmp_path / "marker.txt"
    script = _write_script(
        tmp_path / "write.py",
        f"import pathlib\npathlib.Path({str(marker)!r}).write_text('done')\n",
    )
    assert invoke(["scripts", "add", "write", str(script)]).exit_code == 0
    dry = invoke(["scripts", "run", "write", "--dry-run", "--json"])
    assert dry.exit_code == 0
    payload = parse_json(dry)
    assert payload["dry_run"] is True
    assert payload["command"][0] == "python3"
    assert not marker.exists()

    dry_human = invoke(["scripts", "run", "write", "--dry-run"])
    assert "Would run script 'write'" in dry_human.stdout

    failing = _write_script(
        tmp_path / "fail.py", "import sys\nprint('bad', file=sys.stderr)\nsys.exit(7)\n"
    )
    assert invoke(["scripts", "add", "fail", str(failing)]).exit_code == 0
    failed = invoke(["scripts", "run", "fail", "--json"])
    assert failed.exit_code == 7
    failure_payload = parse_json(failed)
    assert failure_payload["exit_code"] == 7
    assert failure_payload["stderr"].strip() == "bad"
    failure_human = invoke(["scripts", "run", "fail"])
    assert failure_human.exit_code == 7
    assert "exited with code 7" in failure_human.stderr

    slow = _write_script(tmp_path / "slow.py", "import time\ntime.sleep(2)\n")
    assert invoke(["scripts", "add", "slow", str(slow)]).exit_code == 0
    timed_out = invoke(["scripts", "run", "slow", "--timeout", "1", "--json"])
    assert timed_out.exit_code == 4
    timeout_payload = parse_json(timed_out)
    assert timeout_payload["timed_out"] is True
    assert timeout_payload["exit_code"] == 4
    assert "timed out" in invoke(["scripts", "run", "slow", "--timeout", "1"]).stderr.lower()


def test_scripts_run_redacts_sensitive_arguments(invoke, tmp_path):
    script = _write_script(
        tmp_path / "echo.py",
        "import json, sys\nprint(json.dumps(sys.argv[1:]))\n",
    )
    assert invoke(["scripts", "add", "echo", str(script)]).exit_code == 0
    result = invoke(["scripts", "run", "echo", "--json", "--", "--token", "supersecret"])
    assert result.exit_code == 0
    assert "supersecret" not in result.stdout
    payload = parse_json(result)
    assert payload["command"][-2:] == ["--token", "***"]
    assert "supersecret" not in payload["stdout"]
    assert "***" in payload["stdout"]


def test_scripts_unknown_and_corrupt_config(invoke, app_paths, tmp_path):
    assert invoke(["scripts", "run", "missing"]).exit_code == 1
    assert invoke(["scripts", "list", "--json"]).exit_code == 0
    app_paths.scripts_file.parent.mkdir(parents=True, exist_ok=True)
    app_paths.scripts_file.write_text("[scripts.bad]\npath = 5\n", encoding="utf-8")
    invalid = invoke(["scripts", "list"])
    assert invalid.exit_code == 2
    assert "Invalid scripts file" in invalid.stderr


def test_script_to_dict_and_process_exit_code():
    from heybe.core.process import ProcessResult

    def result(
        returncode: int, *, timed_out: bool = False, cancelled: bool = False, dry_run: bool = False
    ):
        return ProcessResult(
            command=("x",),
            resolved_executable="x",
            returncode=returncode,
            stdout="",
            stderr="",
            duration_seconds=0.0,
            dry_run=dry_run,
            timed_out=timed_out,
            cancelled=cancelled,
        )

    assert scripts_service.process_exit_code(result(0)) == 0
    assert scripts_service.process_exit_code(result(7)) == 7
    assert scripts_service.process_exit_code(result(0, timed_out=True)) == 4
    assert scripts_service.process_exit_code(result(0, cancelled=True)) == 130
    assert scripts_service.process_exit_code(result(-9)) == 137
    assert scripts_service.process_exit_code(result(0, dry_run=True)) == 0
