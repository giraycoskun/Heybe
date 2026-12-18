# Music library

Create spotDL playlist folders and keep a local music library synchronized with
spotDL. spotDL is optional, never installed automatically, and must be on `PATH`
or configured under `[tools] spotdl`. A YouTube Music `cookies.txt` is optional.

## Configuration

```toml
[music]
library = "~/Music"
# cookie_file = "~/cookies.txt"
concurrency = 2
```

| Setting | Default | Overrides |
| --- | --- | --- |
| `[music] library` | `~/Music` | `HEYBE_MUSIC_LIBRARY`, `--library PATH` |
| `[music] cookie_file` | unset | `HEYBE_MUSIC_COOKIE_FILE`, `--cookie-file PATH` |
| `[music] concurrency` | `2` (1–32) | `HEYBE_MUSIC_CONCURRENCY`, `--concurrency N` |
| `--dry-run`, `--json`, `--notify` | `false` | |

CLI options override environment variables, which override `config.toml`.
`--library` defaults to `music.library` (`~/Music`), `--cookie-file` defaults
to `music.cookie_file` (unset), and `music sync-all --concurrency` defaults to
`music.concurrency`.

Configure these values without editing TOML:

```bash
heybe config set music.library ~/Music
heybe config set music.cookie_file ~/cookies.txt
heybe config set music.concurrency 3
heybe config unset music.cookie_file
```

Both commands are also available from the [Terminal UI](tui.md) by searching
for `config set` or `config unset`.

Playlist folders live inside the library as `<library>/<name>/`; each folder
holds its `.spotdl` sync file. Every spotDL invocation runs with that playlist
folder as its working directory and uses the output template
`{artists} - {title}.{output-ext}`.

## `music create`

```bash
heybe music create NAME QUERY [--library PATH] [--cookie-file PATH] [--notify]
```

Validate `NAME` as a single folder name (1–120 characters, no leading dot,
path separators, or control characters), create `<library>/<NAME>/`, and run
the initial spotDL sync:

```bash
spotdl sync QUERY --output "{artists} - {title}.{output-ext}" \
  --audio youtube-music --save-file "<library>/<NAME>/<NAME>.spotdl" \
  [--cookie-file PATH]
```

An existing playlist folder is never overwritten; use `music sync NAME`
instead. If the initial sync fails before producing files, an empty newly
created folder is removed.

## `music sync`

```bash
heybe music sync NAME [--library PATH] [--cookie-file PATH] [--notify]
```

Synchronize one playlist folder. Every top-level `*.spotdl` file inside
`<library>/<NAME>/` is passed to `spotdl sync` in sorted order, running from
that folder. Missing folders or a folder without `.spotdl` files produce a
clear error.

## `music sync-all`

```bash
heybe music sync-all [--concurrency N] [--library PATH] [--cookie-file PATH] [--notify]
```

Recursively discover every `.spotdl` file under the music library, sorted by
path, and sync each one in its own parent folder. Distinct playlist folders
sync concurrently in bounded workers (`--concurrency` / `-j`, `1`–`32`;
defaults to `music.concurrency`, `2`). `.spotdl` files that share a folder stay
serialized to avoid concurrent writes to the same output directory. Results
stay in discovery order, runs continue after individual failures, and the
command exits `1` if any playlist failed. JSON output lists every result. An
empty library succeeds with `count: 0`.

## Cookies and spotDL options

Pass a Netscape `cookies.txt` exported for `https://music.youtube.com` using
`--cookie-file`, `[music] cookie_file`, or `HEYBE_MUSIC_COOKIE_FILE`. Heybe
passes the path to `spotdl --cookie-file` and always includes
`--audio youtube-music`. Cookie file contents are never read or printed; the
path is redacted from output, JSON, errors, and dry-run commands.

spotDL's own configuration still controls audio format and bitrate. For YouTube
Music Premium high-bitrate downloads, spotDL recommends `m4a` or `opus` with
`bitrate` set to `disable`.

## Output and dry runs

```bash
heybe music create "Road Trip" "https://open.spotify.com/playlist/..."
heybe music sync "Road Trip"
heybe music sync-all --dry-run
heybe music sync-all --json
```

- `--dry-run` previews commands without creating folders or running spotDL.
- Human runs stream spotDL output and show a progress bar with elapsed time for
  playlist syncs; `--quiet` suppresses informational output and progress.
- `--json`, `--quiet`, `--dry-run`, `--no-color`, and redirected stderr disable
  progress bars.
- JSON output has `operation`, `library`, `dry_run`, `concurrency`, `count`,
  and `results`. Each result includes `playlist`, `folder`, `sync_file`, `ok`,
  `returncode`, `duration_seconds`, `error`, `hint`, `exit_code`, and a
  redacted `command`.
- Missing spotDL exits `3`; validation or usage errors exit `2`; spotDL
  failures exit `1`.
- `--notify` sends an ntfy completion notification through the configured
  `[notify]` server and topic; see [Notifications](notify.md).
