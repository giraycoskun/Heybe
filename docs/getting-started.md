# Getting started

## Requirements

- Python 3.13 or newer
- [uv](https://docs.astral.sh/uv/)
- Optional external tools, never installed automatically:
  - FFmpeg and FFprobe for `heybe media`
  - spotDL for `heybe music` (a YouTube Music `cookies.txt` is optional)

## Install

=== "From PyPI"

    ```bash
    uv tool install heybe
    # or: pipx install heybe
    heybe --version
    ```

=== "From a clone"

    ```bash
    git clone https://github.com/giraycoskun/Heybe.git
    cd Heybe
    uv sync
    uv tool install .
    heybe --version
    ```

=== "From the checkout"

    ```bash
    uv run heybe --help
    uv run python -m heybe --help
    ```

=== "Build only"

    ```bash
    uv build
    ```

To update an installed tool after pulling changes:

```bash
uv tool install --force .
```

## First run

```bash
heybe                       # full-screen terminal UI in a terminal
heybe --help                # command and option overview
heybe config init          # create ~/.config/heybe/config.toml
heybe config set music.library ~/Music  # update a setting
heybe config show          # show effective configuration
```

Running `heybe` without a TTY prints help and exits. In JSON mode (`--json`) no
interactive prompt, progress bar, or terminal UI is started. Use `heybe tui`
to open the terminal UI explicitly; see [Terminal UI](tui.md).

## Global options

```bash
heybe --json system memory
heybe system memory --json
heybe jobs sync --dry-run
heybe dev secret --config /path/to/config.toml
```

| Option | Purpose |
| --- | --- |
| `--help`, `-h` | Show help |
| `--version` | Show version |
| `--verbose`, `-v` | Verbose diagnostics on stderr |
| `--quiet`, `-q` | Suppress informational output |
| `--json` | Valid JSON on stdout, diagnostics on stderr |
| `--no-color` | Disable ANSI colors |
| `--no-input` | Never prompt or open the terminal UI |
| `--dry-run` | Preview side effects |
| `--config PATH` | Alternate `config.toml` |

Global options can be placed before a command group or after a subcommand.

## Shell completion

```bash
heybe --show-completion
heybe --install-completion
```

Bash and zsh are supported. Detection uses `HEYBE_SHELL`, then `SHELL`, then
`shellingham`; set `HEYBE_SHELL=bash` or `HEYBE_SHELL=zsh` explicitly if needed.

## Uninstall

```bash
uv tool uninstall heybe
```

If you synchronized scheduled jobs, disable or remove them and run
`heybe jobs sync` first. Then delete local data if desired:

```bash
rm -rf ~/.config/heybe ~/.local/share/heybe ~/.local/state/heybe ~/.cache/heybe
```
