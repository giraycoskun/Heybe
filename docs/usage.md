# Usage

Every command is available directly. In an interactive terminal, `heybe` with
no arguments opens a searchable menu built from the same command metadata.

## Developer utilities

```bash
heybe dev secret --bytes 32
heybe dev uuid --count 3
heybe dev timestamp --json
heybe dev json format data.json --sort-keys
heybe dev base64 encode "hello world"
heybe dev base64 decode "aGVsbG8gd29ybGQ="
```

`dev json format` and `dev base64` support stdin when the input is omitted or
set to `-`. Generated secrets are never written to history or logs.

## System and files

```bash
heybe system disk
heybe system memory --json
heybe system report
heybe files largest ~/Downloads --limit 20
heybe files duplicates ~/Downloads --json
heybe files checksum archive.tar.gz
```

Filesystem commands are read-only and stream large file hashes. Duplicate
detection groups candidates by size before computing SHA-256 hashes.

## Media

```bash
heybe media info video.mov
heybe media convert video.mov --format mp4
heybe media compress video.mov --preset balanced
heybe media thumbnail video.mov --at 00:00:05
heybe media subtitles list video.mov
heybe media subtitles extract video.mov --stream 2
```

- FFmpeg and FFprobe are optional; missing tools exit `3` with a hint.
- Existing outputs are never overwritten unless `--overwrite` is passed.
- Pass multiple input files to process a batch; use `--concurrency N`.
- Use `--output PATH` for explicit output paths.
- `--dry-run` previews commands without running FFmpeg or creating files.
- Failed or cancelled operations remove temporary output files.

## Music library

Playlist folders live inside `music.library` (default `~/Music`). Each playlist
folder contains its `.spotdl` sync file, and spotDL runs with that folder as its
working directory:

```bash
heybe music create "Road Trip" "https://open.spotify.com/playlist/..."
heybe music sync "Road Trip"
heybe music sync-all --dry-run
heybe music sync-all
```

- `create` creates `<library>/<name>/<name>.spotdl` and runs the initial
  `spotdl sync` in that folder.
- `sync NAME` updates one playlist folder; `sync-all` recursively discovers
  every `.spotdl` file under the library and syncs them in order.
- Pass YouTube Music cookies with `--cookie-file PATH` (or `[music] cookie_file`
  / `HEYBE_MUSIC_COOKIE_FILE`). Heybe passes `--cookie-file`,
  `--audio youtube-music`, and an output template to spotDL.
- `--library PATH` overrides the configured library for any `music` command.
- `--dry-run` previews commands without running spotDL or creating folders.
  Cookie paths are redacted from output, errors, and dry-run previews.
- Format and bitrate can still be set in spotDL's own configuration file; for
  YouTube Music Premium high-bitrate downloads, spotDL recommends `m4a` or
  `opus` with `bitrate` set to `disable`.

## External tools

```bash
heybe tools list
heybe tools doctor
heybe tools ffmpeg version
heybe tools spotdl version
heybe tools spotdl help
```

Override binary locations with `[tools]` in `config.toml` or
`HEYBE_TOOLS_FFMPEG`, `HEYBE_TOOLS_FFPROBE`, `HEYBE_TOOLS_SPOTDL`.

## Notifications

```bash
export HEYBE_DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
# or: export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."

heybe notify discord "Build finished" --dry-run
heybe notify discord "Build finished"
heybe notify providers
```

Discord requests use `[notify] discord_timeout`, handle rate limits and HTTP
failures clearly, and never print the webhook URL.

## Custom scripts

```bash
heybe scripts add greet ./greet.py --description "Say hello"
heybe scripts add backup ./backup.sh \
  --working-dir /srv/data \
  --env BACKUP_MODE='${HEYBE_BACKUP_MODE}' \
  --timeout 120

heybe scripts list
heybe scripts show greet
heybe scripts run greet -- --name "Ada"
heybe scripts remove greet
```

Registration uses explicit interpreters and argument lists without a shell.
`run` forwards arguments after `--`. Removing a registration never deletes the
original script file.

## Scheduled jobs

```bash
heybe jobs list
heybe jobs show disk-report
heybe jobs validate
heybe jobs sync --dry-run
heybe jobs sync
heybe jobs run disk-report
heybe jobs enable disk-report
heybe jobs disable disk-report
heybe jobs history --limit 20
heybe jobs logs disk-report
```

Jobs live in `jobs.toml`; see [Scheduling](scheduling.md) for the schedule
format and native systemd/launchd behavior.

## JSON output and exit codes

`--json` emits machine-readable JSON on stdout with no ANSI codes, progress
bars or prompts. Diagnostics and handled errors go to stderr. Commands that
already print JSON, such as `dev json format`, emit that JSON directly.

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Runtime or external command failure |
| `2` | Usage, validation or configuration error |
| `3` | Required external tool missing |
| `4` | Timeout |
| `130` | Interrupted with Ctrl+C |

`heybe scripts run` and `heybe jobs run` propagate a child command's non-zero
exit code when available.
