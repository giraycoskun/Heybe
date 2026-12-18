"""Shell completion script generation and installation for bash and zsh."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

SUPPORTED_SHELLS = ("bash", "zsh")


def detect_shell(env: Mapping[str, str] | None = None) -> str | None:
    """Return the current shell name, preferring explicit shell environment values."""

    env_map = os.environ if env is None else env
    for key in ("HEYBE_SHELL", "SHELL"):
        raw = env_map.get(key, "").strip()
        if raw:
            return Path(raw).name.lower()
    try:
        import shellingham

        name, _command = shellingham.detect_shell()
    except Exception:
        return None
    return str(name).lower() if name else None


def completion_script(
    shell: str,
    *,
    prog_name: str = "heybe",
    complete_var: str | None = None,
) -> str:
    """Generate the bash or zsh completion script for a Typer application."""

    if shell not in SUPPORTED_SHELLS:
        raise ValueError(f"Unsupported shell: {shell}")
    variable = complete_var or "_" + prog_name.replace("-", "_").upper() + "_COMPLETE"
    function_name = "_" + prog_name.replace("-", "_").replace(".", "_") + "_completion"
    if shell == "bash":
        return (
            f"{function_name}() {{\n"
            "    local IFS=$'\\n'\n"
            '    COMPREPLY=( $( env COMP_WORDS="${COMP_WORDS[*]}" \\\n'
            "                   COMP_CWORD=$COMP_CWORD \\\n"
            f"                   {variable}=complete_bash $1 ) )\n"
            "    return 0\n"
            "}\n"
            "\n"
            f"complete -o default -F {function_name} {prog_name}"
        )
    return (
        f"#compdef {prog_name}\n"
        "\n"
        f"{function_name}() {{\n"
        '  eval $(env _TYPER_COMPLETE_ARGS="${words[1,$CURRENT]}" '
        f"{variable}=complete_zsh {prog_name})\n"
        "}\n"
        "\n"
        f"compdef {function_name} {prog_name}"
    )


def install_completion(
    shell: str,
    *,
    prog_name: str = "heybe",
    home: Path | None = None,
) -> Path:
    """Install a bash or zsh completion script under the user's home directory."""

    if shell not in SUPPORTED_SHELLS:
        raise ValueError(f"Unsupported shell: {shell}")
    home_path = Path.home() if home is None else home
    script = completion_script(shell, prog_name=prog_name) + "\n"
    if shell == "bash":
        completion_path = home_path / ".bash_completions" / f"{prog_name}.sh"
        completion_path.parent.mkdir(parents=True, exist_ok=True)
        completion_path.write_text(script, encoding="utf-8")
        rc_path = home_path / ".bashrc"
        existing = rc_path.read_text(encoding="utf-8") if rc_path.is_file() else ""
        line = f"source '{completion_path}'"
        if line not in existing:
            existing = existing.rstrip("\n") + ("\n" if existing else "") + line + "\n"
            rc_path.write_text(existing, encoding="utf-8")
        return completion_path

    completion_path = home_path / ".zfunc" / f"_{prog_name}"
    completion_path.parent.mkdir(parents=True, exist_ok=True)
    completion_path.write_text(script, encoding="utf-8")
    rc_path = home_path / ".zshrc"
    existing = rc_path.read_text(encoding="utf-8") if rc_path.is_file() else ""
    init_line = "fpath+=~/.zfunc; autoload -Uz compinit; compinit"
    if init_line not in existing:
        existing = existing.rstrip("\n") + ("\n" if existing else "") + init_line + "\n"
        rc_path.write_text(existing, encoding="utf-8")
    return completion_path
