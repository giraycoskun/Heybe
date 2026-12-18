# Scheduling

Heybe manages recurring commands through two native OS backends:

- **systemd user services and timers** on Linux
- **launchd user agents** on macOS

There is no continuously running Heybe daemon. Job definitions live in
`~/.config/heybe/jobs.toml`; `heybe jobs sync` renders native unit/plist files
owned by Heybe and activates or reloads them through the platform's user
scheduler. Both scheduled and manual (`heybe jobs run NAME`) executions call the
same internal job runner.

## Defining jobs

```toml
# ~/.config/heybe/jobs.toml
[jobs.disk-report]
description = "Daily disk report"
command = ["system", "disk"]
schedule = "0 9 * * *"
enabled = true
timeout = 60
prevent_overlap = true
```

| Field | Type | Default | Rules |
| --- | --- | --- | --- |
| `description` | string | `""` | Optional human description |
| `command` | list of strings | required | Non-empty Heybe CLI arguments (for example `["system", "disk"]`); no shell parsing |
| `schedule` | string | required | Five-field cron expression from the supported subset below |
| `enabled` | bool | `true` | Disabled jobs are not installed by `jobs sync`; stale managed files are removed |
| `timeout` | int 1–86400 s | `[jobs] default_timeout` (`300`) | Enforced by the job runner |
| `prevent_overlap` | bool | `true` | Enables per-job non-blocking locking |

Job names must be 1–64 characters, start with a letter or digit, and contain
only letters, digits, dots, underscores, and hyphens. Unknown fields and invalid
values are rejected with clear errors. See [examples/jobs.toml](../examples/jobs.toml).

## Supported cron subset

Heybe deliberately supports a small five-field subset and rejects everything
else instead of producing incorrect native schedules. Fields are local time
(system timezone), separated by whitespace:

| Form | Meaning | Example | systemd `OnCalendar` | launchd mapping |
| --- | --- | --- | --- | --- |
| `* * * * *` | Every minute | every minute | `*-*-* *:*:00` | `StartInterval = 60` |
| `*/N * * * *` | Every `N` minutes, `N` evenly divides 60 (`1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30`) | `*/15 * * * *` | `*-*-* *:00/15:00` | `StartInterval = N*60` |
| `M H * * *` | Daily at `H:M` | `0 9 * * *` | `*-*-* 09:00:00` | `StartCalendarInterval {Hour: 9, Minute: 0}` |
| `M H * * D` | Weekly on weekday `D` at `H:M` | `30 18 * * 1` | `Mon *-*-* 18:30:00` | `StartCalendarInterval {Weekday: 1, Hour: 18, Minute: 30}` |

- `M` is 0–59, `H` is 0–23.
- `D` is a single day: `0`–`7` (`0` and `7` mean Sunday) or a three-letter name
  `SUN`–`SAT`, case-insensitive.
- Minute intervals use step values that evenly divide an hour so every hour
  boundary stays aligned. `*/7` is rejected.
- Rejected examples include six-field cron expressions, `@daily` macros,
  day-of-month or month restrictions (`0 9 1 * *`, `0 9 * 1 *`), weekday ranges
  or lists (`1-5`, `MON-FRI`, `1,3`), and hourly schedules (`0 * * * *`). Errors
  explain the expected subset or exact invalid field.
- `HEYBE_SCHEDULER_BACKEND=systemd` or `launchd` can override platform
  detection (useful for tests and cross-platform validation). Unknown platforms
  and unsupported expressions fail validation/sync clearly.

## Commands

| Command | Behavior |
| --- | --- |
| `heybe jobs list` | List definitions with enabled state, schedule description, timeout, command (sensitive args redacted) |
| `heybe jobs show NAME` | Show one definition |
| `heybe jobs validate` | Validate TOML/models and backend compatibility for every job; invalid config exits `2` with structured errors in JSON mode |
| `heybe jobs enable NAME` | Set `enabled = true` in `jobs.toml` (respects `--dry-run`); prints a reminder to run `jobs sync` |
| `heybe jobs disable NAME` | Set `enabled = false` in `jobs.toml` (respects `--dry-run`) |
| `heybe jobs sync` | Synchronize enabled jobs to the native backend; idempotent |
| `heybe jobs sync --dry-run` | Plan file writes/removals and OS commands without touching files or running commands |
| `heybe jobs run NAME` | Execute a job immediately through the common runner and record history/log |
| `heybe jobs history [--limit N] [--job NAME]` | Show stored execution history, newest first (UTC timestamps) |
| `heybe jobs logs NAME [--execution ID]` | Show the latest (or selected) sanitized execution log |

`enable` and `disable` update `jobs.toml`; run `heybe jobs sync` to apply the
change to the scheduler. Synchronization is idempotent: file contents are
compared, and a second sync with no changes writes nothing and runs no OS
commands.

The scheduled execution command always contains an absolute Heybe executable
path plus `--no-input --no-color jobs run NAME`:

```text
/path/to/heybe --no-input --no-color jobs run disk-report
```

`Runtime.heybe_command` resolves the installed console script (or
`sys.executable -m heybe` as a fallback); `HEYBE_EXECUTABLE` can override it for
testing or custom layouts. The job runner also invokes the job's internal Heybe
command with `--no-input --no-color` and closes stdin for the child process, so
scheduled jobs cannot wait for interactive input.

## systemd backend (Linux)

- **Managed directory**: `$XDG_CONFIG_HOME/systemd/user` (default
  `~/.config/systemd/user`); override with `HEYBE_SYSTEMD_USER_DIR` in tests.
- **Owned files**: `heybe-job-<name>.service` and `heybe-job-<name>.timer`.
  Only files matching that prefix/suffix pattern are managed; unrelated units
  and directories are left untouched.
- **Service unit**: `Type=oneshot` with `ExecStart` containing the quoted
  absolute Heybe command; arguments with spaces/quotes are escaped safely and
  `%` specifiers/`$` expansions are protected.
- **Timer unit**:

  ```ini
  [Unit]
  Description=Heybe timer for Daily disk report

  [Timer]
  OnCalendar=*-*-* 09:00:00
  Persistent=true
  Unit=heybe-job-disk-report.service

  [Install]
  WantedBy=timers.target
  ```

- **Sync behavior**:
  - Stale managed timer files (for removed/disabled jobs) trigger
    `systemctl --user disable --now heybe-job-<name>.timer` before removal.
  - Created/updated unit files are written atomically.
  - If any file changed or was removed, sync runs
    `systemctl --user daemon-reload`.
  - Created/updated timers are enabled with
    `systemctl --user enable --now heybe-job-<name>.timer`.
  - Dry-run reports the planned actions and commands without creating the
    directory, writing files, or invoking `systemctl`.
- **Permissions**: writing unit files does not require root; managing the user
  manager uses `systemctl --user` and requires a working user systemd session
  (not available in all containers/WSL configurations).
- **Login/session requirement**: user services run in the user's systemd manager.
  To keep timers running when the user is not logged in, enable lingering once:
  `loginctl enable-linger "$USER"`. In a logged-in session the user manager is
  already running. `jobs sync` itself talks to the current user manager.
- **Sleep, missed runs, and time**: `Persistent=true` causes a timer whose
  trigger was missed while powered off/asleep to run once when the machine
  starts or wakes. `OnCalendar` uses local system time and follows timezone/DST
  rules as systemd does. systemd timers have a default accuracy window (up to
  ~1 minute depending on system configuration), so schedules are not hard
  real-time alarms.
- **No overlap**: besides the Heybe per-job lock, systemd does not start the
  same oneshot service again while an instance is active.

## launchd backend (macOS)

- **Managed directory**: `~/Library/LaunchAgents` (override with
  `HEYBE_LAUNCHD_AGENTS_DIR` for tests).
- **Owned files**: `com.heybe.job.<name>.plist` with label
  `com.heybe.job.<name>`. Only files matching that prefix are managed; other
  agents are untouched.
- **Plist contents** (XML generated with `plistlib`):
  - `Label`: `com.heybe.job.<name>`
  - `ProgramArguments`: `[absolute-heybe, "--no-input", "--no-color", "jobs", "run", name]`
  - `ProcessType`: `Background`
  - `Comment`: job description when present
  - `StartCalendarInterval`: `{Hour, Minute}` for daily jobs, plus `Weekday`
    for weekly jobs (launchd weekdays use `0`–`6`, Sunday = `0`, Monday = `1`)
  - `StartInterval`: `N * 60` seconds for minute-interval schedules
- **Sync behavior**:
  - For existing updated or removed agents, sync runs
    `launchctl bootout gui/<uid> <plist-path>` before file changes.
  - Created/updated plist files are written atomically; stale managed files are
    removed.
  - For created/updated agents, sync runs
    `launchctl bootstrap gui/<uid> <plist-path>`.
  - A second sync with unchanged definitions performs no writes and no
    `launchctl` commands. Dry-run reports planned actions/commands and writes
    nothing.
- **Login requirement**: LaunchAgents belong to the logged-in user's `gui/<uid>`
  domain. They load at login and run in the user's session; they do not run
  while the user is logged out. System-wide scheduling while logged out would
  require a root LaunchDaemon, which Heybe intentionally does not manage.
- **Minute intervals and sleep**: `StartInterval` counts from when the agent is
  loaded, not necessarily aligned to wall-clock hour boundaries like cron. While
  asleep, launchd does not replay every missed `StartInterval` tick. Calendar
  jobs (`StartCalendarInterval`) that were missed while asleep are generally
  run once when the Mac wakes; repeated missed triggers are not burst-replayed.
  For exact wall-clock minute alignment, consider a daily/weekly schedule or an
  external trigger appropriate to your needs.
- **Time and power**: calendar intervals use local system time. Laptop sleep,
  power management, and launchd throttling can delay background work; this is
  normal for user agents.

## systemd vs launchd at a glance

| Concern | systemd user timers | launchd user agents |
| --- | --- | --- |
| Managed files | `heybe-job-*.service`, `heybe-job-*.timer` | `com.heybe.job.*.plist` |
| Location | `~/.config/systemd/user/` | `~/Library/LaunchAgents/` |
| Reload/activate | `systemctl --user daemon-reload`, `enable --now` | `launchctl bootout`, `bootstrap` |
| Daily/weekly | `OnCalendar` local time | `StartCalendarInterval` |
| Minute intervals | `OnCalendar=*:00/N:00` | `StartInterval=N*60` |
| Missed while off/asleep | `Persistent=true` runs once after boot/wake | Calendar jobs coalesce to once after wake; interval ticks are not replayed |
| Logged-out execution | Works if lingering is enabled | Requires a logged-in GUI user session |
| Timezone/DST | Local system timezone | Local system time |

## Overlap prevention and locking

When `prevent_overlap = true` (the default), the job runner takes a non-blocking
exclusive `fcntl` lock on
`${XDG_STATE_HOME}/heybe/locks/<job-name>.lock`. If another manual or scheduled
execution holds the lock:

- the second attempt does not run the job;
- a history row with status `skipped` is recorded with an explanatory error and
  no log file;
- `jobs run` exits cleanly (status `skipped`, skipped flag in JSON) so an
  overlapping timer tick is not treated as a job failure.

If `prevent_overlap = false`, the lock is bypassed. Lock files are intentionally
left in place (deleting a lock file can race with another process); they contain
no secrets.

## Timeouts

The effective timeout is the job's `timeout` value or
`[jobs] default_timeout` (`300` seconds). On timeout, the process group is
terminated; the runner records status `timeout`, exit code `124`, a sanitized
error (`Timed out after Ns.`), and exits `4` for manual `jobs run`.

## Execution history

SQLite database: `~/.local/share/heybe/history.db`
(override `HEYBE_HISTORY_DB`). The `job_executions` table stores:

| Column | Meaning |
| --- | --- |
| `id` | Execution ID (UUID hex) |
| `job_name` | Job name |
| `started_at` | UTC ISO 8601 timestamp ending in `Z` |
| `ended_at` | UTC ISO 8601 timestamp ending in `Z` |
| `duration_seconds` | Wall-clock duration |
| `exit_code` | Process exit code (`124` for timeout, empty for skipped/start failure) |
| `status` | `success`, `failed`, `timeout`, or `skipped` |
| `error` | Sanitized, length-bounded error summary; no raw command output |
| `log_file` | Path to the sanitized bounded log file, or empty |

Timestamps are stored in UTC internally. Human tables label the start column
`Started (UTC)`. Retention settings in `[jobs]` (`history_retention_days`,
`history_max_entries`) are applied after each execution: expired/excess rows are
deleted, and logs referenced by those rows are removed. The history database
never stores raw stdout/stderr or full environment values.

## Logs

Each execution writes a log file at
`${XDG_STATE_HOME}/heybe/logs/jobs/<job-name>/<execution-id>.log` (override
`HEYBE_LOGS_DIR`). Logs contain header metadata (job, execution ID, UTC
timestamps, duration, status, exit code, redacted command), bounded stdout and
stderr sections, and any sanitized error.

- Output is sanitized with the shared redaction rules (sensitive command-option
  values, webhook URLs, authorization/bearer tokens, query secrets, etc.).
- Each file is truncated to at most `[jobs] log_max_bytes` (default 1 MiB) with
  a `... [truncated]` marker; logs are written atomically with user-only
  permissions.
- `heybe jobs logs NAME` reads the latest execution log for the job;
  `--execution ID` selects a specific run. Log paths are restricted to the
  Heybe logs directory.
- Old log files are deleted when their history rows are pruned.

## Testing and safe development

Never run a real `jobs sync` against your live scheduler during development or
automated tests. Use:

- `heybe jobs validate`
- `heybe jobs sync --dry-run`
- temporary directories via `XDG_CONFIG_HOME`, `XDG_DATA_HOME`,
  `XDG_STATE_HOME`, `HEYBE_SYSTEMD_USER_DIR`, and `HEYBE_LAUNCHD_AGENTS_DIR`
- fake `systemctl`/`launchctl` scripts placed first on `PATH`
- `HEYBE_SCHEDULER_BACKEND=systemd` or `launchd` to select a backend explicitly
- `HEYBE_EXECUTABLE` pointing to a fake executable in job-runner tests

The test suite follows these rules and never registers or activates actual
scheduled jobs.

## Troubleshooting

| Symptom | Likely cause and action |
| --- | --- |
| `Unsupported schedule` / `Invalid schedule` | Use one of the supported subset forms; check minute/hour/day ranges and step divisor of 60 |
| `Scheduling is not supported on platform ...` | Only Linux (systemd) and macOS (launchd) are supported; set `HEYBE_SCHEDULER_BACKEND` only when intentionally testing a backend |
| `systemctl` fails with user bus error | No user systemd manager in this environment (containers/WSL); run on a normal user session or configure systemd |
| launchd `bootstrap` fails | Ensure a logged-in macOS GUI session exists for `gui/<uid>` |
| Timers exist but do not run when logged out | Run `loginctl enable-linger "$USER"` once on Linux; launchd agents require login |
| Job skipped with overlap message | Another execution still holds the per-job lock; wait for it or adjust schedule |
| Job timed out | Increase `timeout` or `[jobs] default_timeout`; inspect `heybe jobs logs NAME` |
| Old history/logs remain | Retention is applied after job executions; run a job or check `[jobs]` retention values |
| Fresh checkout shows commands but no jobs | Define `jobs.toml` or run `heybe config init --jobs`, then `heybe jobs validate` |
