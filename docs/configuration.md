# Configuration

Heybe uses XDG-style paths on both macOS and Linux and never requires
credentials for unrelated commands. Missing configuration files fall back to
built-in defaults; files are created only when requested (`config init`,
`config edit`) or when a feature needs them (job history/logs, script
registration, notifications).

## Paths

| Purpose | Default path | XDG base | Additional override |
| --- | --- | --- | --- |
| Main config | `~/.config/heybe/config.toml` | `XDG_CONFIG_HOME` | `HEYBE_CONFIG` or `--config PATH` |
| Scheduled jobs | `~/.config/heybe/jobs.toml` | `XDG_CONFIG_HOME` | `HEYBE_JOBS_FILE` |
| Script registry | `~/.config/heybe/scripts.toml` | `XDG_CONFIG_HOME` | `HEYBE_SCRIPTS_FILE` |
| Execution history | `~/.local/share/heybe/history.db` | `XDG_DATA_HOME` | `HEYBE_HISTORY_DB` |
| Job logs | `~/.local/state/heybe/logs/` | `XDG_STATE_HOME` | `HEYBE_LOGS_DIR` |
| Job lock files | `~/.local/state/heybe/locks/` | `XDG_STATE_HOME` | derived from state dir |
| Cache | `~/.cache/heybe/` | `XDG_CACHE_HOME` | `HEYBE_CACHE_DIR` |
| systemd user units | `~/.config/systemd/user/` | `XDG_CONFIG_HOME` | `HEYBE_SYSTEMD_USER_DIR` |
| launchd agents | `~/Library/LaunchAgents/` | — | `HEYBE_LAUNCHD_AGENTS_DIR` |

`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, and `XDG_CACHE_HOME` are
read at command invocation time, so overrides apply immediately. Use
`heybe config path` to print the active config file path or
`heybe config path --all` for all resolved paths.

## Precedence

1. **CLI arguments** (for example `--concurrency`, `--timeout`, `--config`)
2. **Environment variables** (`HEYBE_*`)
3. **TOML configuration** (`config.toml`)
4. **Built-in defaults**

For example, media concurrency resolves from `media convert --concurrency`,
then `HEYBE_MEDIA_CONCURRENCY`, then `[media] concurrency` in `config.toml`,
then the default `2`.

## Global options and environment flags

| CLI option | Environment variable | Default | Behavior |
| --- | --- | --- | --- |
| `--verbose`, `-v` | `HEYBE_VERBOSE` | off | Verbose diagnostics on stderr |
| `--quiet`, `-q` | `HEYBE_QUIET` | off | Suppress informational/success output and progress |
| `--json` | `HEYBE_JSON` | off | Machine-readable JSON on stdout |
| `--no-color` | `HEYBE_NO_COLOR` or `NO_COLOR` | off | Disable ANSI colors |
| `--no-input` | `HEYBE_NO_INPUT` | off | Never prompt or open menus |
| `--dry-run` | `HEYBE_DRY_RUN` | off | Preview side effects without applying them |
| `--config PATH` | `HEYBE_CONFIG` | XDG config file | Alternate `config.toml` |
| `--verbose` etc. | truthy: `1`, `true`, `yes`, `on` | | Env flags accept those values |
| `HEYBE_SHELL` | `bash` or `zsh` | `SHELL` / detection | Selects the shell for `--show-completion` and `--install-completion` |

Global options can be placed before a command group or after a command:

```bash
heybe --json system memory
heybe system memory --json
heybe jobs sync --dry-run
```

In `--json` mode, stdout contains only valid JSON (no ANSI, progress bars, or
prompts). Diagnostics go to stderr; Heybe-handled errors are JSON objects on
stderr. Commands that themselves produce JSON (`dev json format`) emit that
JSON on stdout.

## `config.toml`

```toml
[media]
concurrency = 2

[notify]
discord_timeout = 10.0

[jobs]
default_timeout = 300
history_retention_days = 30
history_max_entries = 1000
log_max_bytes = 1048576

[scripts]
default_timeout = 300

[tools]
# ffmpeg = "/usr/local/bin/ffmpeg"
# ffprobe = "/usr/local/bin/ffprobe"
# spotdl = "/usr/local/bin/spotdl"
```

Unknown keys are rejected, so typos are reported by `heybe config validate`
instead of being silently ignored. A complete copyable example is in
[examples/config.toml](../examples/config.toml).

### Settings reference

| Key | Type | Default | Env override | Description |
| --- | --- | --- | --- | --- |
| `media.concurrency` | int 1–32 | `2` | `HEYBE_MEDIA_CONCURRENCY` | Maximum concurrent media batch operations |
| `notify.discord_timeout` | float 0–300 s | `10.0` | `HEYBE_NOTIFY_DISCORD_TIMEOUT` | HTTP timeout for Discord webhook requests |
| `jobs.default_timeout` | int 1–86400 s | `300` | `HEYBE_JOBS_DEFAULT_TIMEOUT` | Timeout for jobs that omit `timeout` |
| `jobs.history_retention_days` | int ≥ 1 | `30` | `HEYBE_JOBS_HISTORY_RETENTION_DAYS` | Delete history and referenced logs older than this |
| `jobs.history_max_entries` | int ≥ 1 | `1000` | `HEYBE_JOBS_HISTORY_MAX_ENTRIES` | Maximum retained history rows |
| `jobs.log_max_bytes` | int ≥ 64 | `1048576` | `HEYBE_JOBS_LOG_MAX_BYTES` | Maximum size of each job log file (truncated with marker) |
| `scripts.default_timeout` | int 1–86400 s | `300` | `HEYBE_SCRIPTS_DEFAULT_TIMEOUT` | Timeout for registered scripts without `timeout` |
| `tools.ffmpeg` | string | unset | `HEYBE_TOOLS_FFMPEG` | Explicit FFmpeg executable path instead of PATH lookup |
| `tools.ffprobe` | string | unset | `HEYBE_TOOLS_FFPROBE` | Explicit FFprobe executable path |
| `tools.spotdl` | string | unset | `HEYBE_TOOLS_SPOTDL` | Explicit spotDL executable path |

A CLI option takes precedence over the corresponding environment/TOML/default
value where one exists (for example media `--concurrency` and script/job
`--timeout` overrides).

## Configuration commands

### `heybe config init`

Creates `config.toml` from the documented template without overwriting an
existing file.

```bash
heybe config init
heybe config init --jobs --scripts
heybe config init --all --force
```

| Option | Effect |
| --- | --- |
| `--jobs` | Also create `jobs.toml` |
| `--scripts` | Also create `scripts.toml` |
| `--all` | Create `config.toml`, `jobs.toml`, and `scripts.toml` |
| `--force` | Overwrite existing files |

Existing files cause exit code `2` unless `--force` is given. With `--dry-run`,
previews which files would be created without writing.

### `heybe config show`

Prints the effective merged configuration as TOML (human mode) or as JSON with
`--json`, including defaults, TOML values, and environment overrides. Secrets
are never modeled in configuration, and configuration output is passed through
redaction.

### `heybe config validate`

Validates the existing `config.toml`. A missing file is an error with a hint to
run `heybe config init`. Invalid TOML, unknown keys, out-of-range values, and
bad environment override values exit `2` with the offending key/path.

### `heybe config path`

Prints the active `config.toml` path. `--all` prints all resolved paths (or a
JSON mapping with `--all --json`).

### `heybe config edit`

Opens `config.toml` using `$VISUAL`, then `$EDITOR`; the editor command may
include arguments (parsed with shell-like quoting, then executed without a
shell). If the config file does not exist, the default template is created
first. `--no-input` and `--json` (without `--dry-run`) refuse to launch an
interactive editor.

## Config file examples

- [examples/config.toml](../examples/config.toml)
- [examples/jobs.toml](../examples/jobs.toml)
- [examples/scripts.toml](../examples/scripts.toml)

## Secrets and redaction

Heybe keeps secrets out of configuration models by default:

- Discord webhook URLs are read from `HEYBE_DISCORD_WEBHOOK_URL` (preferred) or
  `DISCORD_WEBHOOK_URL`. Use `heybe notify providers` to see whether a
  credential is configured without printing it.
- Registered scripts may reference environment variables as `${NAME}` in
  `env` values; the resolved values are passed only to the child process.
- Sensitive option names/assignments (`--token`, `--password`, `API_TOKEN=...`,
  etc.), webhook URLs, authorization headers, bearer tokens, URL credentials,
  and query-string secrets are masked in errors, script/job configuration
  output, logs, history, and redacted command previews.
- `dev secret` never writes generated values to history or logs.

Avoid storing literal credentials in TOML files; prefer environment-variable
references.
