# Architecture

Heybe is a collection of small feature modules around a thin Typer CLI shell.
Business logic never imports Typer and can be called independently.

## Package layout

```text
src/heybe/
  cli.py              # root app, global options, interactive dispatch
  core/               # errors, redaction, paths, config, runtime, process,
                      # registry, Typer helpers, completion, clock
  modules/
    dev/ media/ music/ files/ system/ notify/ scripts/ jobs/ tools/ config/
  integrations/       # FFmpeg, FFprobe, spotDL, Discord, ntfy adapters
  scheduler/          # cron subset, systemd and launchd backends
  storage/            # TOML writer, SQLite history
  ui/                 # Rich output, ASCII logo, Textual TUI, metadata
```

Each module exposes a Typer app from `create_app()` and is listed in
`core/registry.py`. The CLI and terminal UI both read from the registered
command tree.

## Request flow

1. `cli.py` builds the root `HeybeTyper` app and registers module groups from
   the registry.
2. The root callback resolves global flags from CLI and environment
   (`HEYBE_JSON`, `HEYBE_DRY_RUN`, ...).
3. For an interactive root invocation, a `Runtime` object is stored on the
   Typer context and the Textual UI opens. A non-TTY prints help and exits;
   `--json` emits a command catalog.
4. The TUI filters commands from the Typer tree and returns the selected path
   and arguments. It exits, then dispatches those arguments through the normal
   Typer app with the original global flags. Cancellation exits with status
   `130`.
5. Subcommands obtain the runtime from context without eagerly loading config
   or touching the filesystem, call business logic through `execute_action`,
   and render human or JSON output.

`HeybeTyper` injects hidden copies of global options into subcommands so flags
such as `--json`, `--dry-run` and `--config` work after command names too.

## Core services

- **Configuration:** `core/config.py` validates TOML and environment overrides
  with Pydantic (`extra="forbid"`). `core/paths.py` resolves XDG paths at
  invocation time.
- **Output and errors:** `ui/console.py` keeps human results on stdout and
  diagnostics on stderr. JSON mode disables Rich, ANSI, prompts and progress.
  Long-running human commands show Rich progress bars on stderr with deferred
  totals, elapsed time, and optional byte/speed units; streamed output is
  printed above active bars. `--quiet`, `--dry-run`, `--no-color`, and non-TTY
  stderr suppress progress. Exit codes are `0` success, `1` runtime, `2`
  usage/config, `3` missing tool, `4` timeout, `130` interrupted.
- **Redaction:** `core/redaction.py` masks sensitive options, webhook URLs,
  authorization headers, bearer tokens, query secrets, and ntfy topics in
  errors, logs, history and configuration output.
- **Processes:** `core/process.py` is the only subprocess entry point. It uses
  explicit argument lists with `shell=False`, supports cwd/env overrides,
  timeouts, cancellation, streaming callbacks, dry runs, structured results and
  bounded concurrent batches. Timeout or Ctrl+C terminates the child process
  group.
- **Parallel work:** independent items run through `run_bounded_batch` with
  validated worker counts (`1`–`32`) through `validate_concurrency`. Media
  batches (`media.concurrency`), parallel candidate hashing
  (`files.concurrency`), and distinct-folder music syncs
  (`music.concurrency`) expose `--concurrency` / `-j` plus config and
  `HEYBE_<MODULE>_CONCURRENCY` overrides; `tools doctor` runs its three tool
  inspections concurrently. Results preserve input order, output streams are
  locked against interleaving, and work sharing a destination folder or
  ordered scheduler phase stays sequential. New modules and integrations must
  apply the same bounded pattern documented in `AGENTS.md`.
- **Integrations:** `integrations/base.py` provides `BinaryToolAdapter` for
  optional binaries (discovery, version inspection). FFmpeg/FFprobe and spotDL
  adapters build on it; the spotDL adapter builds shell-free `sync` commands for
  playlist creation and library updates. Notifications use a
  `NotificationProvider` protocol with Discord webhook and configurable ntfy
  server/topic providers; shared task-notification handling sends completion
  alerts on success, failure, or cancellation for commands with `--notify`.
- **Scheduling:** `scheduler/cron.py` parses only minute intervals, daily and
  weekly five-field expressions. Backends produce a sync plan of file actions
  and pre/post commands, compare content for idempotency, and manage only
  Heybe-owned files.
- **Persistence:** `storage/history.py` stores execution rows in SQLite with UTC
  timestamps. `modules/jobs/runner.py` shares one runner for manual and scheduled
  jobs, using per-job `fcntl` locks and sanitized bounded logs.

## Deliberate choices

- No plugin framework; built-in modules register in one tuple.
- No daemon; scheduling delegates to native OS facilities.
- Media operations write hidden temporary files and rename atomically on
  success, preventing partial outputs and accidental overwrites.
- Music library sync delegates playlist state to spotDL `.spotdl` files and
  runs spotDL inside each playlist folder with a fixed output template so
  downloads, removals, and renames stay within that folder. `music sync-device`
  mirrors those playlist folders into a managed folder on a mounted MP3-mode
  device with atomic file replacement and optional stale-file pruning.
- Heavy or optional libraries (`httpx`, `psutil`, `textual`, Rich renderers)
  are imported lazily where practical. The TUI metadata collector only reads
  the Typer tree; Textual itself loads when `heybe` or `heybe tui` opens the
  TUI.

To extend Heybe, see [Adding a command](adding-a-command.md) and
[Contributing](development.md).
