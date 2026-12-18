# Media

Local media inspection and FFmpeg processing. FFmpeg and FFprobe are optional
external tools and are never installed automatically; check availability with
`heybe tools doctor`. Missing tools exit with code `3` and an install hint.

## Defaults

| Parameter | Default |
| --- | --- |
| `--output`, `-o` | none (writes beside the input file) |
| `--overwrite` | `false` |
| `--concurrency`, `-j N` | `media.concurrency` from config (`2`) |
| `--dry-run`, `--json`, `--notify` | `false` |
| `compress --preset`, `-p` | `balanced` |
| `thumbnail --at` | `00:00:01` |
| `subtitles extract --format`, `-f` | `srt` |

## `media info`

```bash
heybe media info INPUT [--json]
```

Inspect container metadata and streams with FFprobe. Human output lists format,
duration, size, bit rate, and stream details. JSON returns the normalized
summary with `path`, `format`, and `streams`.

## `media convert`

```bash
heybe media convert INPUT... --format FORMAT [OPTIONS]
```

Convert one or more media files with FFmpeg.

| Option | Description |
| --- | --- |
| `--format`, `-f FORMAT` | Target format: `mp4`, `mkv`, `webm`, `mov`, `avi`, `mp3`, `wav`, `flac`, `ogg`, `m4a`, `aac`, or `gif` |
| `--output`, `-o PATH` | Output file for one input, or an existing directory for a batch |
| `--overwrite` | Allow replacing existing output files |
| `--concurrency`, `-j N` | Parallel operations, `1`–`32`; defaults to `[media] concurrency` |
| `--dry-run` | Preview commands without running FFmpeg or creating files |
| `--json` | Emit structured results |

Default output names are `<stem>.<format>`; converting to the same format uses
`<stem>.converted.<format>`. Existing outputs are refused unless `--overwrite`
is passed. Failed or cancelled conversions remove temporary output files.
Batch operations show a progress bar with completed/total files and elapsed
time on stderr; `--json`, `--quiet`, `--dry-run`, `--no-color`, and non-TTY
stderr suppress it. All four processing commands accept `--notify` to send an
ntfy completion notification; see [Notifications](notify.md).

## `media compress`

```bash
heybe media compress INPUT... [--preset PRESET] [OPTIONS]
```

Compress video files to `<stem>.compressed.mp4`. Presets apply these settings:

| Preset | CRF | Speed | Audio | Max height |
| --- | --- | --- | --- | --- |
| `small` | `30` | `slow` | `96k` | `720` |
| `balanced` (default) | `26` | `medium` | `128k` | `1080` |
| `high` | `22` | `medium` | `192k` | original |

Supports `--output`, `--overwrite`, `--concurrency`, `--dry-run`, and `--json`.

## `media thumbnail`

```bash
heybe media thumbnail INPUT... [--at TIMESTAMP] [OPTIONS]
```

Extract one JPEG frame to `<stem>.thumb.jpg`. `--at` accepts seconds (`5`,
`5.5`), `MM:SS`, or `HH:MM:SS`; the default is `00:00:01`. Supports the common
output, overwrite, concurrency, dry-run, and JSON options.

## `media subtitles`

```bash
heybe media subtitles list INPUT [--json]
heybe media subtitles extract INPUT... --stream N [OPTIONS]
```

- `list` shows subtitle stream indexes, codecs, languages, titles, and default
  flags using FFprobe.
- `extract` requires an absolute `--stream` index from `list`. `--format/-f`
  accepts `srt` (default), `vtt`, or `ass`. Output defaults to
  `<stem>.s<stream>.<format>`.

## Examples

```bash
heybe media info video.mov
heybe media convert video.mov --format mp4
heybe media compress video.mov --preset balanced
heybe media thumbnail video.mov --at 00:00:05
heybe media subtitles list video.mov
heybe media subtitles extract video.mov --stream 2
heybe media convert a.mov b.mov --format mp4 --output ./out --concurrency 2
```

FFmpeg and FFprobe paths can be pinned with `[tools]` in `config.toml` or
`HEYBE_TOOLS_FFMPEG` / `HEYBE_TOOLS_FFPROBE`. See [Configuration](configuration.md)
and [External tools](tools.md). Media operations use atomic temporary files and
never invoke a shell.
