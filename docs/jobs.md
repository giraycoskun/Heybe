# Scheduled jobs

Heybe schedules work with native operating-system facilities:

- **Linux**: systemd user services and timers
- **macOS**: launchd user agents

There is no continuously running Heybe daemon. Manual `heybe jobs run NAME` and
scheduled runs both use the same internal job runner.

## Commands

```bash
heybe jobs list [--json]
heybe jobs show NAME [--json]
heybe jobs validate [--json]
heybe jobs sync [--dry-run] [--json]
heybe jobs run NAME [--dry-run] [--notify] [--json]
heybe jobs enable NAME [--dry-run] [--json]
heybe jobs disable NAME [--dry-run] [--json]
heybe jobs history [--limit N] [--job NAME] [--json]
heybe jobs logs NAME [--execution ID] [--json]
```

- `list` and `show` display definitions from `jobs.toml` with effective
  timeouts (`[jobs] default_timeout`, default `300`).
- `validate` checks `jobs.toml` and backend compatibility; invalid entries exit
  `2`.
- `enable` and `disable` update `jobs.toml`; run `heybe jobs sync` to apply.
- `sync` synchronizes enabled jobs with the native scheduler. `--dry-run` prints
  planned file actions and OS commands without writing files or invoking the
  scheduler.
- `run` executes a job immediately with the shared runner, timeout,
  interruption handling, logs, and history. Human runs stream child output and
  show a progress indicator on stderr; `--dry-run` previews the command.
  `--notify` sends an ntfy completion notification; see [Notifications](notify.md).
- `history` reads SQLite execution rows (default limit `20`, max `1000`).
  `--job` filters to one job name (unset by default); `--json` defaults to
  `false`.
- `logs` prints the latest execution log, or the one selected with
  `--execution ID`.
- `--dry-run`, `--json`, and `--notify` on `run` default to `false`;
  `--dry-run` and `--json` on `sync`, `enable`, and `disable` default to
  `false`.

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

| Field | Rules |
| --- | --- |
| `description` | Optional human description |
| `command` | Non-empty list of Heybe arguments; no shell parsing |
| `schedule` | Five-field cron expression from the supported subset |
| `enabled` | Default `true`; disabled jobs are removed by `jobs sync` |
| `timeout` | Seconds; defaults to `[jobs] default_timeout` (`300`) |
| `prevent_overlap` | Default `true`; enables a non-blocking per-job lock |

Job names are 1–64 characters: letters, digits, dots, underscores, and hyphens,
starting with a letter or digit. Unknown fields and invalid values are rejected.
See `examples/jobs.toml` in the repository.

## Supported cron subset

Schedules use local system time. Unsupported expressions are rejected instead
of being approximated.

| Form | Meaning | Example | launchd mapping |
| --- | --- | --- | --- |
| `* * * * *` | Every minute | every minute | `StartInterval = 60` |
| `*/N * * * *` | Every `N` minutes; `N` divides 60 (`1,2,3,4,5,6,10,12,15,20,30`) | `*/15 * * * *` | `StartInterval = N*60` |
| `M H * * *` | Daily at `H:M` | `0 9 * * *` | `StartCalendarInterval {Hour, Minute}` |
| `M H * * D` | Weekly on one weekday `D` at `H:M` | `30 18 * * 1` | adds `Weekday` |

- `M` is `0`–`59`, `H` is `0`–`23`.
- `D` is `0`–`7` (`0` and `7` mean Sunday) or `SUN`–`SAT`.
- Rejected: six-field expressions, `@daily` macros, day-of-month or month
  restrictions, weekday ranges/lists (`1-5`, `MON-FRI`, `1,3`), hourly schedules
  (`0 * * * *`), and minute steps that do not divide 60 (`*/7`).

## Sync and scheduling behavior

Sync compares managed files with desired content, so repeated runs are
idempotent and touch only Heybe-owned files. `--dry-run` reports planned file
actions and OS commands without writing files or invoking the scheduler.

Scheduled commands always use an absolute Heybe executable path and pass
`--no-input --no-color jobs run NAME`. Child processes also receive `--no-input`
and closed stdin, so scheduled jobs cannot wait for interactive input.
`HEYBE_EXECUTABLE` overrides the executable for tests or custom layouts.

## Native backends

| Concern | systemd (Linux) | launchd (macOS) |
| --- | --- | --- |
| Managed files | `heybe-job-*.service`, `heybe-job-*.timer` | `com.heybe.job.*.plist` |
| Location | `~/.config/systemd/user/` (`HEYBE_SYSTEMD_USER_DIR`) | `~/Library/LaunchAgents/` (`HEYBE_LAUNCHD_AGENTS_DIR`) |
| Activation | `systemctl --user daemon-reload`, `enable --now` | `launchctl bootout`, `bootstrap` |
| Daily/weekly | `OnCalendar` | `StartCalendarInterval` |
| Minute interval | `OnCalendar=*:00/N:00` | `StartInterval=N*60` |
| Missed while off/asleep | `Persistent=true` runs once after boot/wake | calendar jobs run once after wake; interval ticks are not replayed |
| Logged-out execution | works with lingering enabled | requires a logged-in GUI session |

`HEYBE_SCHEDULER_BACKEND=systemd|launchd` selects a backend explicitly; this is
primarily for testing.

### systemd limitations

- Requires a working `systemctl --user` session; some containers and WSL setups
  do not provide one.
- Enable lingering once with `loginctl enable-linger "$USER"` to keep timers
  running while you are logged out.
- `OnCalendar` uses local system time and follows timezone/DST rules; timers
  have a small accuracy window (up to about a minute).

### launchd limitations

- LaunchAgents belong to the logged-in user's `gui/<uid>` domain and do not run
  while the user is logged out. Root LaunchDaemons are not managed.
- `StartInterval` counts from agent load time, not necessarily from the top of
  the hour. Missed interval ticks are not replayed after sleep.
- Laptop sleep, power management, and launchd throttling can delay background
  work.

## Locking, history, and logs

With `prevent_overlap = true`, a second execution while the first is still
running records status `skipped` and does not run the job. The manual run exit
code is `0`. Set `prevent_overlap = false` to bypass the lock.

History is stored in SQLite at `~/.local/share/heybe/history.db` (override
`HEYBE_HISTORY_DB`) with UTC timestamps: execution ID, job name, start/end time,
duration, exit code, status (`success`, `failed`, `timeout`, `skipped`),
sanitized error, and log path. Rows older than `history_retention_days` or beyond
`history_max_entries` are pruned after executions, and referenced logs are
removed. Timeout runs are recorded with status `timeout` and exit code `124`;
manual `jobs run` exits `4`.

Each run writes a sanitized log to
`~/.local/state/heybe/logs/jobs/<job>/<execution-id>.log` (override
`HEYBE_LOGS_DIR`), bounded to `log_max_bytes` bytes and truncated with a marker.
Logs and history mask credentials, webhook URLs, and sensitive command
arguments; history does not store raw command output.

## Configuration reference

`[jobs]` settings (`default_timeout`, `history_retention_days`,
`history_max_entries`, `log_max_bytes`) and path overrides are listed in
[Configuration](configuration.md).

## Safe development and testing

Never run a real `jobs sync` against your live scheduler in tests. Use:

- `heybe jobs validate` and `heybe jobs sync --dry-run`
- temporary `XDG_*` directories plus `HEYBE_SYSTEMD_USER_DIR` and
  `HEYBE_LAUNCHD_AGENTS_DIR`
- `HEYBE_SCHEDULER_BACKEND=systemd|launchd` to select a backend explicitly
- fake `systemctl`/`launchctl` scripts first on `PATH`
- `HEYBE_EXECUTABLE` pointing to a fake Heybe executable in job-runner tests

Generation of `heybe-job-*` systemd units and `com.heybe.job.*.plist` launchd
agents is idempotent and only manages Heybe-owned files.
