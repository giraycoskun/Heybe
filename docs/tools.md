# External tools

Discover optional external binaries and inspect their versions without Heybe
installing or modifying them. Supported tools are FFmpeg, FFprobe, and spotDL.
Dependency checks happen only when a tools command or a feature needing the
binary runs, never at CLI startup.

## Supported tools

| Tool | Used by | Install hint |
| --- | --- | --- |
| `ffmpeg` | `heybe media` | Install with your system package manager |
| `ffprobe` | `heybe media` | Distributed with FFmpeg |
| `spotdl` | `heybe music` | `uv tool install spotdl` |

Missing binaries exit `3` with an install hint when a feature requires them.

## `tools list`

```bash
heybe tools list [--json]
```

Show every supported tool with availability, resolved executable path, and
description. JSON returns `tools` entries with `name`, `description`,
`available`, `executable`, and `install_hint`.

## `tools doctor`

```bash
heybe tools doctor [--json]
```

Inspect every supported tool concurrently, reporting its resolved path, version
output, or missing/error details. Results keep the stable tool order. JSON
includes `tools` (with `version` and `error` fields) and `all_available`.

## Tool-specific inspection

```bash
heybe tools ffmpeg version [--json]
heybe tools ffprobe version [--json]
heybe tools spotdl version [--json]
heybe tools spotdl help [--json]
```

- `ffmpeg version` and `ffprobe version` print the first version line.
- `spotdl version` prints the first `spotdl --version` line.
- `spotdl help` runs `spotdl --help` and prints its help text.
- Invalid subcommands exit `2` with the valid action.

JSON payloads include `tool`, the command output (`version` or `help`), and
`executable`.

## Overriding binary paths

By default Heybe searches `PATH`. Pin explicit paths in `config.toml`:

```toml
[tools]
ffmpeg = "/usr/local/bin/ffmpeg"
ffprobe = "/usr/local/bin/ffprobe"
spotdl = "/usr/local/bin/spotdl"
```

Or configure them from the CLI or [Terminal UI](tui.md):

```bash
heybe config set tools.ffmpeg /usr/local/bin/ffmpeg
heybe config set tools.ffprobe /usr/local/bin/ffprobe
heybe config set tools.spotdl /usr/local/bin/spotdl
heybe config unset tools.spotdl   # return to PATH lookup
```

Environment overrides are `HEYBE_TOOLS_FFMPEG`, `HEYBE_TOOLS_FFPROBE`, and
`HEYBE_TOOLS_SPOTDL`, following CLI/config precedence in
[Configuration](configuration.md). See [Media](media.md) and
[Music library](music.md) for the commands that use these tools.
