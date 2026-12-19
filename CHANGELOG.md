# Changelog

All notable changes to Heybe are documented in this file.

## [0.3.0] - 2026-12-19

### Added

- `music create` can reuse an existing playlist directory after explicit
  approval: interactive runs prompt before overwriting, non-interactive runs
  require `--overwrite`, and `--dry-run` previews the replacement without
  prompting or deleting anything. A non-directory file or symbolic link at the
  playlist path is refused.
- Grouped TUI main menu: the first screen lists built-in command groups, and
  selecting a group shows its commands and detailed command pane.
- TUI parameter details now show default values for optional parameters,
  including flags and command arguments.
- TUI now uses separate input fields for each command parameter and checkboxes
  for boolean flags, with live preview and keyboard focus navigation for
  required, repeatable, and multi-value arguments.
- Progress bars now cover long-running commands: music create, sync, sync-all,
  and sync-device; scripts run; jobs run; files largest, duplicates, and
  checksum.
  Bars support deferred totals, indeterminate tasks, and byte/speed display,
  stream output above the bar, and clear when finished. JSON, quiet, dry-run,
  no-color, and non-TTY runs suppress progress.
- TUI documentation now includes current screenshots of the command-group
  menu, per-parameter form fields, flag checkboxes, repeatable values, and the
  narrow-terminal layout.
- Bounded parallel execution is now used for independent work: `music sync-all`
  syncs distinct playlist folders concurrently (`music.concurrency`,
  `HEYBE_MUSIC_CONCURRENCY`, `--concurrency/-j`), `files duplicates` hashes
  candidates concurrently (`files.concurrency`, `HEYBE_FILES_CONCURRENCY`,
  `--concurrency/-j`), and `tools doctor` inspects all tools concurrently.
  Results keep deterministic order, shared-folder music targets stay
  serialized, JSON reports include `concurrency`, and streamed output writes
  are thread-safe.
- `AGENTS.md` and contributor docs now require future modules and integrations
  to use bounded concurrency via `run_bounded_batch` for independent work,
  preserve order, and serialize shared-target or dependent operations.
- `music sync-device` mirrors spotDL playlist folders to a mounted Shokz
  MP3-mode headset or other MP3 player. `music.device_path` /
  `HEYBE_MUSIC_DEVICE_PATH` and `music.device_folder` /
  `HEYBE_MUSIC_DEVICE_FOLDER` configure the mount root and managed destination
  folder (`Heybe` by default). Audio files are copied incrementally with
  bounded concurrency and atomic replacements, `--device` / `--device-folder`
  override configuration, `--delete` prunes stale audio and empty folders only
  inside the managed folder, and `--dry-run`, `--json`, `--notify`, progress
  output, and sanitized per-file errors are supported. Destination matching
  follows target filesystem case/Unicode behavior and reports file or folder
  collisions, symlinked targets or path components are refused, a hidden
  metadata cache avoids rereading coarse-timestamp files while same-size
  content changes are still detected, cancellation is checked through copies,
  folder creation, and pruning, empty playlist folders are previewed as
  `mkdir`, root-level `.spotdl` files are rejected, and `--delete` refuses
  incomplete discovery or an empty playlist set.
- Notifications now support ntfy through `notify.ntfy_server`,
  `notify.ntfy_topic`, and `notify.ntfy_timeout` (with `HEYBE_NOTIFY_NTFY_*`
  overrides), the `notify ntfy MESSAGE [--title TITLE]` command, redacted
  topics, and provider status. Long-running media, music, scripts, jobs, and
  files commands accept `--notify` to send an ntfy completion notification on
  success, failure, or cancellation after validating configuration before the
  task starts; notification failures print a warning without changing the task
  exit code.
- TUI text copy support: mouse selection can be copied with `Ctrl+C`, `Ctrl+Y`,
  or `Cmd+C`; `Ctrl+Y` copies the current command line when nothing is
  selected, and `Ctrl+C` cancels only when there is no selection.
- `config init` now prints the available configuration as syntax-highlighted
  TOML after creating files.

### Changed

- CLI help and command documentation now state config-backed default values for
  media concurrency, music library/cookies, script timeouts, and related options.
- Bumped the package version to `0.3.0`.

## [0.2.0] - 2026-12-18

### Added

- Full-screen Textual terminal UI opened by `heybe` in an interactive terminal
  or explicitly with `heybe tui`, built dynamically from the registered Typer
  command tree with searchable commands, synopses, parameters, required
  argument placeholders, shell-style argument input, live command preview, and
  dispatch through the normal CLI after exit.
- Kilim logo rendered as dim ASCII art behind the command detail pane.
- `config set KEY VALUE` and `config unset KEY` commands for validated updates
  to settings such as `music.library`, `music.cookie_file`, `media.concurrency`,
  and `tools.ffmpeg` / `tools.ffprobe` / `tools.spotdl`; both commands appear
  in the TUI command browser and support dry-run, JSON output, and redaction
  for sensitive values.
- Dedicated [Terminal UI](docs/tui.md) documentation page and `0.2.0` release
  notes.

### Changed

- Replaced the Questionary interactive menu and dependency with the Textual
  TUI and `textual>=8.2.0`, loaded lazily when the UI launches.
- Bare `heybe` keeps help and `--json` catalog behavior outside an interactive
  terminal; explicit `heybe tui` rejects non-TTY sessions, `--no-input`, and
  `--json` with exit code `2`. Cancelling the TUI with `Ctrl+C` exits without
  running a command and returns status `130`.
- Root JSON help now includes the `tui` command.
- Bumped the package version to `0.2.0`.

## [0.1.1] - 2026-12-18

### Added

- New logo assets (`docs/assets/logo.svg` and `logo.png`) and a concise README
  with badges, current project status, installation, quick start, and links to
  the documentation site.
- Dedicated documentation pages for each command module and integration:
  `dev`, `media`, `music`, `files`, `system`, `notify`, `scripts`, `jobs`,
  `tools`, and `configuration`.
- `Docs` GitHub Actions workflow that builds MkDocs Material with `--strict`
  and deploys to GitHub Pages from `main`.
- New `music` module for spotDL playlist folders and library synchronization:
  `heybe music create NAME QUERY` creates a playlist folder inside the music
  library, writes its `.spotdl` sync file, and runs the initial sync;
  `heybe music sync NAME` updates one playlist folder; and
  `heybe music sync-all` recursively discovers every `.spotdl` file in the
  library and syncs them in order.
- Music library and cookie settings (`music.library`, `music.cookie_file`,
  `HEYBE_MUSIC_LIBRARY`, `HEYBE_MUSIC_COOKIE_FILE`) plus `--library` /
  `--cookie-file` command overrides. spotDL sync passes `--audio youtube-music`
  and `--cookie-file` when configured, with cookie paths redacted in output and
  dry-run commands.
- `Publish` GitHub Actions workflow that verifies release tags, tests, builds,
  smoke-tests the wheel and sdist, and publishes to PyPI with Trusted
  Publishing.

### Changed

- Bumped the package version to `0.1.1`.
- PyPI package metadata now includes project URLs, keywords, classifiers,
  an SPDX license expression, the `py.typed` marker, and absolute links in the
  README description; the Documentation URL points to GitHub Pages.
- Documented the MIT license in the README and documentation site footer.
- Installation docs now show `uv tool install heybe`, `pipx install heybe`, and
  `pip` in addition to installing from a local checkout.

## [0.1.0] - 2026-12-18

### Added

- Initial release of the Heybe CLI toolkit with a `src/` package layout,
  Hatchling build backend, uv environment/lockfile support, and the `heybe`
  console script.
- Root Typer CLI with interactive Questionary menu, non-TTY help behavior,
  shell completion support, global options (`--verbose`, `--quiet`, `--json`,
  `--no-color`, `--no-input`, `--dry-run`, `--config`, `--version`, `--help`),
  and global options accepted before or after commands.
- Rich human output, machine-readable JSON output without ANSI/progress/prompts,
  diagnostics on stderr, consistent exit codes, and graceful Ctrl+C handling.
- XDG-based configuration with Pydantic validation, `tomllib` parsing,
  environment overrides, defaults, `config init/show/validate/path/edit`
  commands, and example configuration files.
- Shared shell-free process runner with executable discovery, argument lists,
  working directories, environment overrides, timeouts, captured and streamed
  output, cancellation, dry-run support, sensitive-argument redaction,
  structured results, and bounded concurrent batches.
- Developer utilities: `dev secret`, `dev uuid`, `dev timestamp`,
  `dev json format`, and `dev base64 encode/decode` with stdin support.
- System utilities: `system disk`, `system memory`, and `system report` using
  standard library helpers and psutil where portability benefits.
- Filesystem utilities: read-only `files largest`, `files duplicates` (size
  grouping before streaming hashes), and `files checksum`.
- Optional external tool adapters and CLI for FFmpeg, FFprobe, and spotDL
  inspection: `tools list`, `tools doctor`, `tools ffmpeg version`,
  `tools spotdl version`, and `tools spotdl help`.
- Media utilities wrapping local files with FFmpeg/FFprobe: `media info`,
  `media convert`, `media compress` presets, `media thumbnail`, and
  `media subtitles list/extract`, including batch inputs, configurable
  concurrency, dry-run previews, no default overwrites, and temporary output
  cleanup on failures.
- Notification provider interface with a Discord webhook provider, environment
  credential resolution, HTTP timeouts, status/rate-limit handling, dry runs,
  and `notify discord` / `notify providers` commands.
- Custom script registration in `scripts.toml` with Python/Bash/executable
  support, explicit interpreters and argument lists, working directories,
  `${VAR}` environment references, timeouts, descriptions, argument forwarding,
  and removal that never deletes the original script.
- Scheduled jobs defined in `jobs.toml`, validated cron subset (minute
  intervals, daily, weekly), common internal job runner, per-job locking,
  native systemd user service/timer and launchd user agent planners, idempotent
  synchronization, dry-run sync, enable/disable commands, and scheduler
  ownership guards.
- SQLite execution history with UTC timestamps, sanitized errors and log
  references, `jobs history`, `jobs logs`, configurable retention, and bounded
  sanitized log files.
- Comprehensive pytest suite covering CLI/config/redaction/process/dev/system/
  files/tools/notify/media/scripts/cron/schedulers/jobs/interactive behavior,
  plus GitHub Actions CI for Linux and macOS.
- Documentation: MkDocs Material site with concise home, getting-started,
  usage, configuration, scheduling, architecture, contributing and
  troubleshooting pages, plus README, AGENTS.md, CONTRIBUTING.md and example
  TOML files.

### Notes

- External binaries remain optional and are never installed automatically.
- spotDL is user-installed; Heybe never installs it or fetches credentials on
  your behalf.
- Scheduling supports a deliberately small five-field cron subset and rejects
  unsupported expressions instead of generating incorrect schedules.
- No continuously running Heybe daemon is used; systemd user timers require a
  working user systemd session (enable lingering for logged-out execution) and
  launchd agents require a macOS GUI login session.
