# Heybe

**A personal toolkit for everyday commands and automation.**

Heybe is a modular command-line toolkit for developers and homelab users. It
provides one consistent interface for developer utilities, local media
processing, music library synchronization, filesystem inspection, system
reporting, notifications, custom scripts, external tool discovery, and native
scheduled jobs.

Target platforms:

- macOS on Apple Silicon
- Ubuntu Linux on x86_64
- Headless Linux homelab servers and VPS instances

## Features

- **Developer utilities**: secure secrets, UUIDs, timestamps, JSON formatting,
  and base64 encoding/decoding.
- **Media utilities**: FFprobe inspection and FFmpeg conversion, compression,
  thumbnails, and subtitle extraction with batch processing and presets.
- **Music library**: create spotDL playlist folders, sync them with YouTube
  Music cookies, and recursively sync every `.spotdl` playlist in your library.
- **Filesystem utilities**: read-only largest-file reporting, duplicate
  detection (grouped by size before hashing), and streaming checksums.
- **System utilities**: disk, memory, and combined system reports with
  human-readable and JSON output.
- **Notifications**: a provider interface with Discord webhooks as the first
  provider, HTTP timeouts, rate-limit handling, and safe dry runs.
- **Custom scripts**: register existing Python, Bash, or executable scripts
  with arguments, working directories, environment-variable references, and
  timeouts. Removing a registration never deletes the script file.
- **Scheduled jobs**: manage jobs in `jobs.toml` and synchronize them with
  native systemd user timers (Linux) or launchd user agents (macOS) without a
  long-running Heybe daemon.
- **History and logs**: SQLite execution history, per-job locking, bounded and
  sanitized logs, and configurable retention.
- **Interactive selection**: running `heybe` in a terminal opens a searchable
  menu built from the same command metadata as the CLI. Non-interactive runs
  print help and exit immediately.
- **Automation-friendly output**: global JSON mode, diagnostics on stderr,
  consistent exit codes, dry-run support, and shell completion for bash/zsh.

## Requirements

- Python 3.13 or newer
- [uv](https://docs.astral.sh/uv/)
- Optional external binaries (never installed automatically):
  - FFmpeg and FFprobe for `heybe media`
  - spotDL for `heybe music`

## Installation

Install the published package from PyPI:

```bash
uv tool install heybe
# or
pipx install heybe
# or
python -m pip install --user heybe
heybe --version
```

To develop from source, clone the repository and sync the environment:

```bash
git clone https://github.com/giraycoskun/Heybe.git
cd Heybe
uv sync
```

Run Heybe from the checkout, or install the local checkout as a standalone
user tool:

```bash
uv run heybe --help
uv run heybe
uv tool install .
```

Other supported entry points:

```bash
uv build
uv run python -m heybe --help
```

### Uninstallation

```bash
uv tool uninstall heybe
```

To remove locally stored configuration, history, logs, and cache:

```bash
rm -rf ~/.config/heybe ~/.local/share/heybe ~/.local/state/heybe ~/.cache/heybe
```

If you synchronized scheduled jobs, first disable or remove them and run
`heybe jobs sync`, then delete any remaining `heybe-job-*` systemd user units or
`com.heybe.job.*.plist` launchd agents. See [docs/scheduling.md](https://github.com/giraycoskun/Heybe/blob/dev/docs/scheduling.md).

## Quick start

```bash
# Interactive menu (interactive terminal only)
heybe

# Create and inspect configuration
heybe config init
heybe config show

# Developer utilities
heybe dev secret --bytes 32
heybe dev uuid --count 3
heybe dev timestamp --json
heybe dev json format data.json --sort-keys
heybe dev base64 encode "hello world"

# System and filesystem inspection
heybe system disk
heybe system memory --json
heybe files largest ~/Downloads --limit 10
heybe files duplicates ~/Downloads --json
heybe files checksum ./archive.tar.gz

# Media (FFmpeg is optional; install it separately)
heybe media info video.mov
heybe media convert video.mov --format mp4
heybe media compress video.mov --preset balanced
heybe media thumbnail video.mov --at 00:00:05
heybe media subtitles list video.mov
heybe media subtitles extract video.mov --stream 2

# Music library (spotDL is optional; install it separately)
heybe music create "Road Trip" "https://open.spotify.com/playlist/..."
heybe music sync "Road Trip"
heybe music sync-all --dry-run
heybe music sync-all

# Check optional external tools
heybe tools list
heybe tools doctor
heybe tools ffmpeg version
heybe tools spotdl version
heybe tools spotdl help

# Send a Discord notification (requires a webhook environment variable)
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
heybe notify discord "Build finished"
heybe notify discord "Preview only" --dry-run

# Register and run a local script
heybe scripts add greet ./greet.py --description "Say hello"
heybe scripts run greet -- --name "Ada"
heybe scripts remove greet
```

### Scheduled jobs

```toml
# ~/.config/heybe/jobs.toml
[jobs.disk-report]
description = "Daily disk report"
command = ["system", "disk"]
schedule = "0 9 * * *"
enabled = true
timeout = 60
prevent_overlap = true
```

```bash
heybe jobs validate
heybe jobs sync --dry-run
heybe jobs sync
heybe jobs run disk-report
heybe jobs history --limit 20
heybe jobs logs disk-report
```

See [docs/scheduling.md](https://github.com/giraycoskun/Heybe/blob/dev/docs/scheduling.md) for the supported cron subset,
systemd and launchd behavior, and platform limitations.

## CLI conventions

### Global options

Global options work before a group and after subcommands:

```bash
heybe --json system memory
heybe system memory --json
heybe jobs sync --dry-run
heybe dev secret --config /path/to/config.toml
```

| Option | Purpose |
| --- | --- |
| `--help`, `-h` | Show help and exit |
| `--version` | Show the Heybe version and exit |
| `--verbose`, `-v` | Enable verbose diagnostics on stderr |
| `--quiet`, `-q` | Suppress informational output |
| `--json` | Emit machine-readable JSON on stdout |
| `--no-color` | Disable colored output |
| `--no-input` | Never prompt or open menus |
| `--dry-run` | Preview side effects without performing them |
| `--config PATH` | Use an alternate `config.toml` path |

### JSON output

With `--json`, stdout contains valid JSON only, without progress bars, ANSI
codes, or interactive prompts. Diagnostics and errors go to stderr (as JSON
objects for Heybe-handled errors). Commands that already produce formatted
JSON, such as `heybe dev json format`, emit that JSON as their result.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Runtime or external command failure |
| `2` | Usage, validation, or configuration error |
| `3` | Required external tool is missing |
| `4` | Timeout |
| `130` | Interrupted with Ctrl+C |

`heybe scripts run` and `heybe jobs run` propagate a child command's non-zero
exit code when available.

### Shell completion

Heybe uses Typer/Click completion for bash and zsh:

```bash
heybe --show-completion
heybe --install-completion
```

The current shell is detected from `HEYBE_SHELL`/`SHELL` (falling back to
`shellingham`). `--show-completion` prints the completion script for bash or zsh
without modifying your shell configuration; set `HEYBE_SHELL=bash` or
`HEYBE_SHELL=zsh` to choose explicitly.

## Configuration

Heybe uses XDG-style paths on both macOS and Linux:

```text
~/.config/heybe/config.toml
~/.config/heybe/jobs.toml
~/.config/heybe/scripts.toml
~/.local/share/heybe/history.db
~/.local/state/heybe/logs/
~/.local/state/heybe/locks/
~/.cache/heybe/
```

XDG environment variables (`XDG_CONFIG_HOME`, `XDG_DATA_HOME`,
`XDG_STATE_HOME`, `XDG_CACHE_HOME`) are respected. Values follow this
precedence: CLI option, environment variable, TOML configuration, built-in
default. See [docs/configuration.md](https://github.com/giraycoskun/Heybe/blob/dev/docs/configuration.md) and
[examples/config.toml](https://github.com/giraycoskun/Heybe/blob/dev/examples/config.toml).

## Custom scripts

Scripts are registered explicitly in `scripts.toml` (or with `heybe scripts
add`). Heybe uses explicit interpreter/argument lists and never invokes a
shell. Extra arguments after `--` are forwarded to the script unchanged.

```toml
[scripts.backup-notes]
description = "Backup notes"
path = "/home/me/scripts/backup_notes.py"
interpreter = "python3"
working_directory = "/home/me"
timeout = 120
env = { BACKUP_MODE = "${HEYBE_BACKUP_MODE}" }
```

Environment values may reference environment variables as `${NAME}`; they are
resolved at run time, and missing variables produce a clear configuration
error. Sensitive environment keys are redacted from configuration output. See
[examples/scripts.toml](https://github.com/giraycoskun/Heybe/blob/dev/examples/scripts.toml).

## Notifications

Discord is the first notification provider. Credentials are read only from
environment variables:

```bash
export HEYBE_DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."  # preferred
# or
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
```

`heybe notify providers` shows whether credentials are configured without
printing secrets. HTTP requests use the configured timeout, treat Discord's
200/204 responses as success, and report rate limits and HTTP failures clearly.
The provider interface makes adding a second provider such as Telegram
straightforward; see [docs/adding-a-command.md](https://github.com/giraycoskun/Heybe/blob/dev/docs/adding-a-command.md).

## External tools

FFmpeg, FFprobe, and spotDL are optional and never installed automatically.
Use `heybe tools list` to discover them and `heybe tools doctor` to inspect
versions. Missing tools produce exit code `3` with an installation hint. Paths
can be overridden in `config.toml` under `[tools]` or via `HEYBE_TOOLS_FFMPEG`,
`HEYBE_TOOLS_FFPROBE`, and `HEYBE_TOOLS_SPOTDL`.

## Music library

`heybe music` manages spotDL playlist folders under `[music] library` (default
`~/Music`):

```bash
heybe music create "Road Trip" "https://open.spotify.com/playlist/..."
heybe music sync "Road Trip"
heybe music sync-all --dry-run
heybe music sync-all
```

`create` creates `<library>/<name>/<name>.spotdl` and runs the initial spotDL
sync inside that folder. `sync NAME` updates one playlist folder, while
`sync-all` discovers every folder containing `.spotdl` files and syncs them in
order. Pass YouTube Music cookies with `--cookie-file PATH`, or configure
`[music] cookie_file` / `HEYBE_MUSIC_COOKIE_FILE`. Heybe passes `--cookie-file`
and `--audio youtube-music` to spotDL and redacts cookie paths from output.
`--library PATH` and `HEYBE_MUSIC_LIBRARY` override the configured library.

## Development

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
uv run mkdocs build --strict
uv build
```

The test suite uses Typer's `CliRunner`, temporary XDG directories, fake or
mocked external binaries, and mocked HTTP transports. It never sends real
notifications or registers real scheduled jobs.

See [CONTRIBUTING.md](https://github.com/giraycoskun/Heybe/blob/dev/CONTRIBUTING.md), [AGENTS.md](https://github.com/giraycoskun/Heybe/blob/dev/AGENTS.md), and the
documentation index below.

## Project layout

```text
src/heybe/
    __init__.py
    __main__.py
    cli.py                 # root Typer app, global options, interactive dispatch
    core/                  # errors, redaction, paths, config, runtime, process, registry, typer helpers
    modules/
        dev/               # secrets, UUIDs, timestamps, JSON, base64
        media/             # FFmpeg/FFprobe operations
        music/             # spotDL playlist folders and library sync
        files/             # largest, duplicates, checksums
        system/            # disk, memory, report
        notify/            # notification service and CLI
        scripts/           # custom script registry and runner
        jobs/              # jobs.toml, job runner, history/log commands
        tools/             # external tool discovery and inspection
        config/            # config commands
    integrations/          # FFmpeg/FFprobe/spotDL/Discord adapters
    scheduler/             # cron subset, systemd and launchd backends
    storage/               # TOML writer, SQLite history, locking helpers
    ui/                    # Rich output, formatting, interactive menu
tests/                     # unit and integration tests
docs/                      # architecture and user documentation
examples/                  # example configuration files
```

## Documentation

The documentation site is built with MkDocs Material:

```bash
uv run mkdocs serve -a 127.0.0.1:8000   # live preview
uv run mkdocs build --strict            # verify build
```

- [Documentation home](https://github.com/giraycoskun/Heybe/tree/dev/docs)
- [Getting started](https://github.com/giraycoskun/Heybe/blob/dev/docs/getting-started.md)
- [Usage](https://github.com/giraycoskun/Heybe/blob/dev/docs/usage.md)
- [Configuration](https://github.com/giraycoskun/Heybe/blob/dev/docs/configuration.md)
- [Scheduling](https://github.com/giraycoskun/Heybe/blob/dev/docs/scheduling.md)
- [Architecture](https://github.com/giraycoskun/Heybe/blob/dev/docs/architecture.md)
- [Adding a command or adapter](https://github.com/giraycoskun/Heybe/blob/dev/docs/adding-a-command.md)
- [Contributing](https://github.com/giraycoskun/Heybe/blob/dev/docs/development.md)
- [Troubleshooting](https://github.com/giraycoskun/Heybe/blob/dev/docs/troubleshooting.md)
- [CONTRIBUTING.md](https://github.com/giraycoskun/Heybe/blob/dev/CONTRIBUTING.md) and [CHANGELOG.md](https://github.com/giraycoskun/Heybe/blob/dev/CHANGELOG.md)

## Troubleshooting

- **`Required executable '...' was not found`**: install the optional tool or
  set its path in `config.toml` under `[tools]`. Use `heybe tools doctor` to
  inspect the search result.
- **`Output file already exists`**: pass `--overwrite` or choose another
  `--output` path. Heybe never overwrites media outputs by default.
- **Configuration errors**: run `heybe config validate`; errors identify the
  file and offending key.
- **Notification errors**: check `DISCORD_WEBHOOK_URL` /
  `HEYBE_DISCORD_WEBHOOK_URL` and use `--dry-run` to preview without sending.
- **Scheduler sync fails**: systemd user timers need a working `systemctl --user`
  session; launchd agents require a logged-in macOS GUI session. Use
  `heybe jobs validate` and `heybe jobs sync --dry-run` first. See
  [docs/scheduling.md](https://github.com/giraycoskun/Heybe/blob/dev/docs/scheduling.md).

## License

MIT
