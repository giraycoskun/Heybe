---
hide:
  - navigation
  - toc
---

# Heybe

**A personal toolkit for everyday commands and automation.**

<p class="badges">
  <span class="badge">Python 3.13+</span>
  <span class="badge">macOS</span>
  <span class="badge">Linux</span>
  <span class="badge">uv</span>
</p>

One focused CLI for developer utilities, local media processing, music library
synchronization, filesystem inspection, system reports, notifications, custom
scripts, external tool discovery, and native scheduled jobs.

[Get started](getting-started.md){ .md-button .md-button--primary }
[Browse commands](usage.md){ .md-button }

<div class="grid cards" markdown>

- :material-console-line: **Everyday commands**

    Generate secrets, UUIDs and timestamps, format JSON and base64, inspect
    disks and memory, and find large files, duplicates or checksums.

- :material-filmstrip: **Local media and music**

    Inspect, convert, compress and thumbnail local media with FFmpeg, extract
    subtitles, and create or sync spotDL playlist folders with YouTube Music
    cookies. Preview everything with `--dry-run`.

- :material-bell-ring: **Notifications and scripts**

    Send Discord webhook notifications with safe timeouts, or register your own
    Python, Bash and executable scripts with arguments, environment references
    and timeouts.

- :material-calendar-clock: **Scheduled jobs**

    Define jobs in `jobs.toml` and sync native systemd user timers on Linux or
    launchd agents on macOS. No background daemon required.

- :material-shield-check: **Safe automation**

    Shell-free process execution, JSON output without ANSI or prompts, dry
    runs, consistent exit codes, per-job locks, and credential redaction.

- :material-tune-vertical: **Simple configuration**

    XDG paths, Pydantic validation, TOML files, environment overrides and
    CLI > environment > TOML > default precedence.

</div>

## Quick start

```bash
git clone https://github.com/giraycoskun/Heybe.git
cd Heybe
uv sync
uv tool install .
heybe
```

```bash
heybe --help
heybe dev secret --bytes 32
heybe --json system report
heybe jobs validate
heybe jobs sync --dry-run
```

!!! tip "Interactive first"

    Run `heybe` in a terminal to open a searchable command menu. Outside a
    terminal it prints help and exits without waiting. Every command is also
    available directly with explicit arguments and options.
