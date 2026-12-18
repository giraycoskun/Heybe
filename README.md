<p align="center">
  <img src="https://raw.githubusercontent.com/giraycoskun/Heybe/main/docs/assets/logo.png" alt="Heybe logo" width="144">
</p>

# Heybe

**A personal toolkit for everyday commands and automation.**

[![PyPI](https://img.shields.io/pypi/v/heybe.svg)](https://pypi.org/project/heybe/)
[![Python](https://img.shields.io/pypi/pyversions/heybe.svg)](https://pypi.org/project/heybe/)
[![CI](https://github.com/giraycoskun/Heybe/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/giraycoskun/Heybe/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-3f51b5.svg)](https://giraycoskun.github.io/Heybe/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/giraycoskun/Heybe/blob/main/LICENSE)

Heybe is a focused Python CLI for developers and homelab users. It brings
developer utilities, local media and spotDL music workflows, system and file
inspection, notifications, custom scripts, and native scheduled jobs under one
consistent interface with JSON output and dry-run support. Long-running tasks
show progress bars on stderr in interactive terminals, run independent batch
work with bounded concurrency, and can send an ntfy alert when they finish.

## Status

- **Release:** `0.2.0` (Beta), published on [PyPI](https://pypi.org/project/heybe/)
- **Documentation:** published on [GitHub Pages](https://giraycoskun.github.io/Heybe/)
- **Platforms:** Python 3.13+ on macOS and Linux
- **License:** [MIT](https://github.com/giraycoskun/Heybe/blob/main/LICENSE)
- **Branches:** development on `dev`; releases are published from `main`

## Install

```bash
uv tool install heybe
# or
pipx install heybe
# or
python -m pip install --user heybe
```

FFmpeg, FFprobe, and spotDL are optional external tools and are never installed
automatically. Check them with `heybe tools doctor`.

## Quick start

```bash
heybe                       # full-screen terminal UI
heybe config init           # create ~/.config/heybe/config.toml
heybe config set music.library ~/Music
heybe dev secret --bytes 32
heybe --json system report
heybe files largest ~/Downloads --limit 10
heybe media info video.mp4
heybe music sync-all --dry-run
heybe jobs validate
```

## Documentation

| Guide | Details |
| --- | --- |
| [Getting started](https://giraycoskun.github.io/Heybe/getting-started/) | Installation, first run, global options, completion |
| [Developer utilities](https://giraycoskun.github.io/Heybe/dev/) | Secrets, UUIDs, timestamps, JSON formatting, base64 |
| [Media](https://giraycoskun.github.io/Heybe/media/) | FFprobe info, conversion, compression, thumbnails, subtitles |
| [Music library](https://giraycoskun.github.io/Heybe/music/) | spotDL playlist folders, cookies, library and Shokz/MP3-device sync |
| [Filesystem](https://giraycoskun.github.io/Heybe/files/) | Largest files, duplicates, streaming checksums |
| [System](https://giraycoskun.github.io/Heybe/system/) | Disk usage, memory, combined system report |
| [Notifications](https://giraycoskun.github.io/Heybe/notify/) | Discord and ntfy delivery, task completion alerts, provider status |
| [Custom scripts](https://giraycoskun.github.io/Heybe/scripts/) | Registration, environment references, execution |
| [Scheduled jobs](https://giraycoskun.github.io/Heybe/jobs/) | `jobs.toml`, native timers, history, logs, locking |
| [External tools](https://giraycoskun.github.io/Heybe/tools/) | FFmpeg, FFprobe, and spotDL discovery and versions |
| [Terminal UI](https://giraycoskun.github.io/Heybe/tui/) | Searchable command browser, argument preview, key bindings |
| [Configuration](https://giraycoskun.github.io/Heybe/configuration/) | XDG paths, settings, overrides, config set/unset |

Project guides: [Architecture](https://giraycoskun.github.io/Heybe/architecture/),
[Release notes (0.2.0)](https://giraycoskun.github.io/Heybe/release-notes/0.2.0/),
[Adding a command](https://giraycoskun.github.io/Heybe/adding-a-command/),
[Contributing](https://giraycoskun.github.io/Heybe/development/),
[Troubleshooting](https://giraycoskun.github.io/Heybe/troubleshooting/), and
[Changelog](https://github.com/giraycoskun/Heybe/blob/main/CHANGELOG.md).

## Development

```bash
uv sync
uv run pytest
uv run mkdocs build --strict
```

See [CONTRIBUTING.md](https://github.com/giraycoskun/Heybe/blob/main/CONTRIBUTING.md)
for the full check suite, conventions, and release process.

## License

MIT © 2026 Giray Coşkun. See [LICENSE](https://github.com/giraycoskun/Heybe/blob/main/LICENSE).
