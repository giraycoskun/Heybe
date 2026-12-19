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
# device_path = "/Volumes/OpenSwim"
device_folder = "Heybe"
```

| Setting | Default | Overrides |
| --- | --- | --- |
| `[music] library` | `~/Music` | `HEYBE_MUSIC_LIBRARY`, `--library PATH` |
| `[music] cookie_file` | unset | `HEYBE_MUSIC_COOKIE_FILE`, `--cookie-file PATH` |
| `[music] concurrency` | `2` (1–32) | `HEYBE_MUSIC_CONCURRENCY`, `--concurrency N` |
| `[music] device_path` | unset | `HEYBE_MUSIC_DEVICE_PATH`, `--device PATH` |
| `[music] device_folder` | `Heybe` | `HEYBE_MUSIC_DEVICE_FOLDER`, `--device-folder NAME` |
| `--delete` | `false` | |
| `--dry-run`, `--json`, `--notify` | `false` | |

CLI options override environment variables, which override `config.toml`.
`--library` defaults to `music.library` (`~/Music`), `--cookie-file` defaults
to `music.cookie_file` (unset), `--concurrency` defaults to
`music.concurrency`, `--device` defaults to `music.device_path`, and
`--device-folder` defaults to `music.device_folder`.

Configure these values without editing TOML:

```bash
heybe config set music.library ~/Music
heybe config set music.cookie_file ~/cookies.txt
heybe config set music.concurrency 3
heybe config set music.device_path /Volumes/OpenSwim
heybe config set music.device_folder Heybe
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
heybe music create NAME QUERY [--library PATH] [--cookie-file PATH] [--overwrite] [--notify]
```

Validate `NAME` as a single folder name (1–120 characters, no leading dot,
path separators, or control characters), create `<library>/<NAME>/`, and run
the initial spotDL sync:

```bash
spotdl sync QUERY --output "{artists} - {title}.{output-ext}" \
  --audio youtube-music --save-file "<library>/<NAME>/<NAME>.spotdl" \
  [--cookie-file PATH]
```

If `<library>/<NAME>/` already exists, `music create` asks for approval before
reusing it. Approving clears the folder contents and runs the new sync; declining
leaves the folder untouched and exits `2`. `--overwrite` approves replacing the
folder explicitly for scripts, `--json`, and `--no-input` runs without a prompt.
A file or symbolic link at the playlist path is refused. `--dry-run` previews
the overwrite without prompting or deleting anything. If the initial sync fails
on a newly created folder, an empty folder is removed; an overwritten existing
folder is left in place for inspection.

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

## `music sync-device`

```bash
heybe music sync-device [--library PATH] [--device PATH] [--device-folder NAME] \
  [--delete] [--concurrency N] [--notify]
```

Mirror the spotDL playlist folders to a mounted Shokz headset or other
MP3-mode device. Connect the device over USB and put it in MP3/file-transfer
mode so its storage is mounted, then point `music.device_path` or `--device`
at the mount root:

```bash
# macOS example
heybe config set music.device_path "/Volumes/OpenSwim Pro"

# Linux example
heybe config set music.device_path "/run/media/$USER/OpenSwim"

heybe music sync-all
heybe music sync-device --dry-run
heybe music sync-device
```

Every non-root folder in the music library that contains a `.spotdl` file is
treated as a playlist and mirrored as a folder under `<device>/<device_folder>/`
(`<device>/Heybe` by default). Root-level `.spotdl` files are rejected; move
each playlist into its own folder. Nested playlist folders keep their relative
layout, while other files on the device outside the managed folder are never
touched. The device mount root must already exist as a real directory; the
managed folder beneath it is created when needed. A missing mount is rejected
rather than creating a fake mount folder on the host.

- Regular, non-hidden, non-symlink audio files with `.mp3`, `.flac`, `.wav`,
  `.m4a`, or `.aac` extensions are copied directly without transcoding.
  `.spotdl` files, hidden files, symlinks, images, and other documents are
  ignored. spotDL's own configuration controls the download format; choose MP3
  there if your device needs it.
- Destination names follow the target filesystem's naming rules. On
  case-insensitive or normalization-insensitive volumes (typical FAT, exFAT,
  and APFS mounts), names are compared after Unicode NFC normalization and case
  folding so aliases are never deleted as stale; colliding source audio files
  or playlist folders fail with a clear collision error instead of racing
  writes or merging. On case-sensitive volumes, names such as `Song.mp3` and
  `song.mp3` stay distinct, and an exact-case rename under `--delete` removes
  the old-cased file.
- The managed target folder and every path component beneath it must not be a
  symbolic link. Symlinked source files are skipped; symlinked source
  directories or `.spotdl` files are reported as scan failures and block
  `--delete`. Destination symlinks fail instead of being followed or replaced.
- Unchanged files are skipped using a hidden `.heybe-sync-cache.json` metadata
  cache in the managed folder. It records source and destination size, mtime,
  ctime, and source inode, so coarse FAT/exFAT timestamps do not cause full
  rereads on every sync while same-size source changes are still detected even
  when the source mtime is preserved. Cache misses with equal size are compared
  byte-for-byte; a missing or corrupt cache is rebuilt automatically, and
  `--dry-run` never writes it. New files are copied and changed files are
  replaced atomically via a temporary file; interrupted or cancelled copies
  clean up temporary files and do not leave partial tracks. Cancellation is
  also checked during folder creation and empty-folder pruning.
- Empty playlist folders are mirrored as empty folders; `--dry-run` reports the
  planned `mkdir` action and progress totals include folder creation.
- `--delete` also removes audio files inside the managed device folder that no
  longer exist in the library, then prunes empty folders. It never touches
  files outside the managed folder. Without `--delete`, stale files remain.
  `--delete` refuses to run when library discovery is incomplete or finds zero
  `.spotdl` playlist folders, preventing a misconfigured library path from
  wiping the device. If one playlist folder cannot be enumerated, its target
  subtree is protected from pruning while other files continue syncing.
- Copy operations use bounded concurrency (`--concurrency` / `-j`, `1`–`32`;
  defaults to `music.concurrency`, `2`) and report progress on stderr. JSON,
  quiet, dry-run, no-color, and non-TTY runs suppress the progress bar.
- The managed device folder and the library must be separate paths; overlapping
  paths are rejected. The folder name must be a single folder name without path
  separators or a leading dot, and the managed target folder itself must not be
  a symlink.
- `--dry-run` validates paths and previews copies, updates, folder creation,
  and deletions without creating folders or writing/deleting files on the
  device.
- JSON output has `operation` (`sync-device`), `library`, `device`,
  `device_folder`, `target`, `dry_run`, `delete`, `concurrency`, `count`
  (playlist folder count), `playlists`, `file_count`, `copied`, `updated`,
  `skipped`, `deleted`, `folders_created`, `failed`, `bytes_copied`, and
  `results`. Each result includes `playlist`, `folder`, `relative_path`,
  `source`, `destination`, `action` (`copy`, `update`, `skip`, `delete`,
  `mkdir`, or `scan`), `size_bytes`, `ok`, `error`, `hint`, and `exit_code`.
  During `--dry-run`, action counts describe planned work and `bytes_copied` is
  `0`.
- A missing device path exits `2` with a hint to set `music.device_path` or
  pass `--device`; a missing mount exits `1`; invalid folders, overlapping
  paths, root-level `.spotdl` files, symlinked managed targets, and `--delete`
  refusals exit `2`. Per-file copy, delete, mkdir, stat, collision, symlink, or
  library-scan errors are reported, other work continues where safe, and the
  command exits `1`.
- `--notify` sends an ntfy completion notification through the configured
  `[notify]` server and topic; see [Notifications](notify.md).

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
heybe music sync-device --dry-run
```

- `--dry-run` previews commands without creating folders, clearing existing
  playlist folders, or running spotDL.
- Human runs stream spotDL output and show a progress bar with elapsed time for
  playlist syncs; `--quiet` suppresses informational output and progress.
- `--json`, `--quiet`, `--dry-run`, `--no-color`, and redirected stderr disable
  progress bars.
- `music create`, `music sync`, and `music sync-all` JSON output has
  `operation`, `library`, `dry_run`, `overwrite`, `concurrency`, `count`, and
  `results`. Each result includes `playlist`, `folder`, `sync_file`, `ok`,
  `returncode`, `duration_seconds`, `error`, `hint`, `exit_code`, and a
  redacted `command`. `music sync-device` uses the device report fields
  described above.
- Missing spotDL exits `3`; validation or usage errors exit `2`; spotDL
  failures exit `1`.
- `--notify` sends an ntfy completion notification through the configured
  `[notify]` server and topic; see [Notifications](notify.md).
