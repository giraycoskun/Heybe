# Architecture

Heybe is designed as a collection of small feature modules around a thin CLI
shell. Each module owns its command-line definitions and business logic, while
shared services handle configuration, process execution, persistence,
scheduling, notifications, and terminal output.

## Package layout

```text
src/heybe/
    __init__.py            # package name and version
    __main__.py            # python -m heybe entry point
    cli.py                 # root Typer app, global options, interactive dispatch
    core/
        errors.py          # HeybeError hierarchy and exit codes
        redaction.py       # credential/sensitive argument redaction
        paths.py           # XDG-style AppPaths resolution
        config.py          # Pydantic settings models, TOML/env loading
        runtime.py         # invocation-scoped Runtime and flag resolution
        process.py         # shell-free ProcessRunner and bounded batches
        registry.py        # built-in ModuleSpec registry
        typer_utils.py     # HeybeTyper, new_group, global options, execute_action
        clock.py           # UTC timestamp formatting/parsing
    modules/
        dev/               # business logic + CLI
        media/
        files/
        system/
        notify/
        scripts/
        jobs/
        tools/
        config/
    integrations/
        base.py            # BinaryToolAdapter and ToolInspection
        ffmpeg.py          # FFmpegAdapter and FFprobeAdapter
        spotdl.py          # SpotDLAdapter (local inspection only)
        notifications.py   # NotificationProvider protocol and DeliveryResult
        discord.py         # DiscordProvider
    scheduler/
        cron.py            # CronSchedule subset parser/mappers
        backend.py         # ScheduledJob, SyncPlan, SchedulerBackend, selection
        systemd.py         # systemd user service/timer backend
        launchd.py         # launchd user agent plist backend
    storage/
        toml.py            # deterministic TOML writer and atomic file writes
        history.py         # SQLite execution history
    ui/
        console.py         # Output renderer: human, JSON, progress, errors
        format.py          # byte/duration/timestamp formatting
        menu.py            # Questionary interactive menu over Typer metadata
```

Feature modules follow a consistent shape: `service.py` contains importable
business logic and models, and `cli.py` builds a Typer app with `new_group`.
`__init__.py` re-exports `create_app` for the registry.

## Startup and command dispatch

1. `heybe.cli` creates the root `HeybeTyper` app and registers every
   `ModuleSpec` from `core/registry.py`. Loading the registry entries also
   defines the interactive menu's group summaries; heavy integrations
   (`httpx`, `psutil`, `questionary`, Rich renderables) are imported lazily.
2. The root callback resolves global options from CLI flags and environment
   variables (`HEYBE_VERBOSE`, `HEYBE_QUIET`, `HEYBE_JSON`,
   `HEYBE_NO_COLOR`/`NO_COLOR`, `HEYBE_NO_INPUT`, `HEYBE_DRY_RUN`).
3. With no subcommand:
   - An interactive TTY (and no `--no-input`/`--json`) launches the Questionary
     menu, built by traversing the generated Typer/Click command tree so command
     names, help text, and required parameters come from the real CLI metadata.
   - A non-TTY prints root help and exits `0` without waiting.
   - `--json` without a command emits a machine-readable command catalog.
4. With a subcommand, a `Runtime` object is stored on the Typer context without
   eagerly loading config or touching the filesystem. Each leaf command receives
   it via `runtime_from_context(ctx)`.
5. `HeybeTyper` wraps command callbacks so hidden copies of global flags also
   work after subcommand names (`heybe jobs sync --dry-run`). The wrapper applies
   non-`None` overrides to the runtime (and can switch `--config` path) before
   the command body runs.
6. Command bodies are thin: obtain runtime, call business logic through
   `execute_action(runtime, action)`, then render human or JSON output.

Business logic modules do not import Typer and never call prompts, Rich
printing, `sys.exit`, or process termination. They raise expected errors from
`core/errors.py`; `execute_action` converts them into diagnostics and exit codes
at the CLI boundary.

## Runtime, configuration, and paths

`core/paths.py` computes XDG-style paths dynamically from `os.environ` or an
explicit mapping (useful for tests). No paths are hardcoded at import time.
`Runtime` holds paths, environment, output renderer, and lazily loaded
`HeybeConfig` and `ProcessRunner` instances.

Configuration precedence is:

1. CLI arguments (for example `media convert --concurrency`)
2. Environment variables (`HEYBE_MEDIA_CONCURRENCY`, `HEYBE_JOBS_*`, ...)
3. TOML `config.toml`
4. Built-in defaults

`config.toml` is parsed with `tomllib`, overridden by validated environment
values, then validated by Pydantic models with `extra="forbid"`. Configuration
is loaded lazily on first access, so `--help`, `--version`, non-TTY help, and
commands that do not use configuration avoid unnecessary work. Missing config
files mean defaults; `config validate` treats a missing file as an error.
Secrets are never stored in config models.

## Output, JSON mode, and errors

`ui/console.py` provides one `Output` object per invocation:

- Human results go to stdout via a lazily created Rich console.
- Diagnostics (warnings, errors, debug messages, progress bars) go to stderr.
- `--json` disables ANSI and Rich output, suppresses progress, and emits JSON
  only through `emit_json` or explicit raw JSON commands. Errors handled by
  Heybe become JSON objects on stderr. Usage errors from Typer still use
  Click's normal stderr path.
- `--no-color`, `NO_COLOR`, and `--quiet` reconfigure consoles consistently.
- `--dry-run` is carried on the runtime; destructive commands preview their
  actions and skip side effects.

Exit codes are defined in `ExitCode`: `0` success, `1` runtime failure, `2`
usage/configuration, `3` missing external dependency, `4` timeout, `130`
interrupted. Child exit codes are propagated where meaningful (`scripts run`,
`jobs run`).

Redaction lives in `core/redaction.py` and is shared by process errors,
notification errors, script/job configuration output, logs, history errors, and
error rendering. It masks sensitive option names and assignments, Discord and
generic webhook URLs, authorization headers, bearer tokens, URL credentials,
query-string secrets, and known secret values.

## Shared process execution

`core/process.py` is the only place subprocesses are launched:

- `ProcessRunner.find`/`resolve` locate binaries via `shutil.which` (respecting
  PATH overrides) or configured absolute/relative executable paths.
- `run` always uses `shell=False` with an explicit argument list, supports
  working directories, merged environment overrides, stdin text, captured and
  streamed output callbacks, timeouts, cancellation events, dry-run mode, and
  `check` on/off.
- Child processes run in a new session; timeout, cancellation, or Ctrl+C
  terminates the process group before returning/raising.
- Errors include the redacted command and a short sanitized stderr/stdout line,
  never raw sensitive values.
- `ProcessResult` is a structured record with command, resolved executable,
  returncode, output, duration, and dry-run/timeout/cancelled flags.
- `run_bounded_batch` executes workers with a bounded thread pool, preserves
  item order, captures per-item exceptions, supports completion callbacks, and
  cancels pending work on keyboard interrupt.

Media batch operations use this service and write to hidden temporary files
with the final format suffix, then rename atomically on success. Failures and
cancellations remove temporary files.

## External integrations and notifications

`integrations/base.py` defines `BinaryToolAdapter` (discovery, version command,
inspection) and `ToolInspection` for optional binaries. Concrete adapters in
`integrations/ffmpeg.py` and `integrations/spotdl.py` add operation-specific
methods and command builders. `modules/tools/service.py` registers adapters by
name and resolves path overrides from `config.toml` or environment variables.
Adapters are optional: missing binaries produce `DependencyMissingError` with an
install hint; nothing is installed automatically.

Notifications use the `NotificationProvider` protocol in
`integrations/notifications.py`. `DiscordProvider` accepts an injectable client
factory for tests, validates messages, reads credentials from environment
variables, applies timeouts, and maps HTTP statuses into clear
`NotificationError`s. `modules/notify/service.py` is the single provider factory
so future providers (for example Telegram) can be added without touching the
CLI beyond registering the provider name.

## Scheduling, locking, history, and logs

`modules/jobs` owns job configuration (`jobs.toml`), validation, runner
orchestration, and CLI commands. `scheduler/` owns the native backends:

- `CronSchedule` parses a deliberately small five-field subset (minute
  intervals, daily, weekly) and maps it to systemd `OnCalendar` expressions and
  launchd `StartCalendarInterval`/`StartInterval` dictionaries. Unsupported
  forms are rejected with actionable errors rather than approximated.
- `SchedulerBackend` defines `validate_job`, `plan_sync`, and a template
  `sync` method that executes planned pre-commands, file actions, and
  post-commands. Backends compare desired managed files with on-disk content so
  synchronization is idempotent and only touches Heybe-owned files.
- Both backends generate commands using an absolute Heybe executable path
  (`Runtime.heybe_command`, overridable with `HEYBE_EXECUTABLE`) and pass
  `--no-input --no-color jobs run JOB`.

`modules/jobs/runner.py` is the common runner used by both manual `jobs run`
and scheduler-invoked `jobs run`. It:

1. Builds the inner command list (absolute executable plus `--no-input
   --no-color` plus job arguments) and never uses a shell.
2. Acquires a per-job non-blocking `fcntl` lock under `${XDG_STATE_HOME}/heybe/locks`
   when `prevent_overlap` is enabled. A contended run records a `skipped`
   history row and exits cleanly without executing the job.
3. Runs the command with the job timeout, capturing bounded output for the log
   and writing a sanitized log file under
   `${XDG_STATE_HOME}/heybe/logs/jobs/<job>/<execution_id>.log`.
4. Stores one `job_executions` row in SQLite
   (`${XDG_DATA_HOME}/heybe/history.db`) with execution ID, job name, UTC
   start/end timestamps, duration, exit code, status, sanitized error, and log
   file reference. History stores no raw command output.
5. Prunes rows older than `history_retention_days` or beyond
   `history_max_entries` and removes logs referenced by deleted rows. Log files
   are capped at `log_max_bytes` before writing.

## Testing strategy

Tests use pytest, Typer's `CliRunner`, isolated temporary XDG directories, fake
executable scripts on `PATH` or configured paths, `httpx.MockTransport` for
notification provider behavior, and fake `systemctl`/`launchctl`/Heybe
executables for scheduler and job runner tests. HTTP is never sent to real
endpoints, and no real systemd timers or launchd agents are registered.

## Deliberate constraints

- No plugin framework or dynamic discovery: built-in modules register in one
  tuple, and external tools are explicit adapters.
- No background Heybe daemon: scheduling delegates to native OS facilities.
- Global options after subcommands are implemented by injecting hidden options
  through a small Typer wrapper rather than relying on Click internals.
- Media operations always use temporary outputs and atomic replacement to
  prevent partial output files and accidental overwrites.
