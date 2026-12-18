---
hide:
  - navigation
  - toc
---

<p align="center">
  <img src="assets/logo.png" alt="Heybe logo" width="144">
</p>

# Heybe

**A personal toolkit for everyday commands and automation.**

<p class="badges">
  <span class="badge">Python 3.13+</span>
  <span class="badge">macOS</span>
  <span class="badge">Linux</span>
  <span class="badge">MIT License</span>
</p>

Heybe is one focused CLI for developer utilities, local media processing, music
library synchronization, filesystem and system inspection, notifications,
custom scripts, external tool discovery, and native scheduled jobs.

[Get started](getting-started.md){ .md-button .md-button--primary }
[PyPI package](https://pypi.org/project/heybe/){ .md-button }
[Configuration](configuration.md){ .md-button }

## Commands

Each module has its own page with commands, options, examples, and JSON output.

| Page | Covers |
| --- | --- |
| [Developer utilities](dev.md) | Secrets, UUIDs, timestamps, JSON formatting, base64 |
| [Media](media.md) | FFprobe info, FFmpeg conversion, compression, thumbnails, subtitles |
| [Music library](music.md) | spotDL playlist folders, YouTube Music cookies, library and MP3-device sync |
| [Filesystem](files.md) | Largest files, duplicate detection, streaming checksums |
| [System](system.md) | Disk usage, memory, combined machine report |
| [Notifications](notify.md) | Discord and ntfy delivery, completion alerts, provider status |
| [Custom scripts](scripts.md) | Script registration, environment references, execution |
| [Scheduled jobs](jobs.md) | `jobs.toml`, native timers, history, logs, locking |
| [External tools](tools.md) | FFmpeg, FFprobe, and spotDL discovery and versions |
| [Terminal UI](tui.md) | Searchable command browser, argument preview, key bindings |
| [Configuration](configuration.md) | XDG paths, settings, environment overrides, config set/unset |

## Quick start

```bash
uv tool install heybe

heybe                       # full-screen terminal UI in a terminal
heybe --help                # command overview
heybe config init           # create ~/.config/heybe/config.toml
heybe dev secret --bytes 32
heybe --json system report
```

!!! tip "Current status"

    Heybe **0.2.0** is published on [PyPI](https://pypi.org/project/heybe/)
    under the [MIT License](https://github.com/giraycoskun/Heybe/blob/main/LICENSE).
    Development happens on `dev`; releases are published from `main`.

## Development

```bash
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
uv run mkdocs build --strict
uv build
```

See [Contributing](development.md) and
[Adding a command](adding-a-command.md) for project workflows.
