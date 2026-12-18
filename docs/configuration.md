# Configuration

Heybe uses XDG-style paths on macOS and Linux, validates configuration with
Pydantic, and never requires credentials for unrelated commands.

## Paths

| Purpose | Default path | Override |
| --- | --- | --- |
| Main config | `~/.config/heybe/config.toml` | `--config`, `HEYBE_CONFIG` |
| Scheduled jobs | `~/.config/heybe/jobs.toml` | `HEYBE_JOBS_FILE` |
| Script registry | `~/.config/heybe/scripts.toml` | `HEYBE_SCRIPTS_FILE` |
| History database | `~/.local/share/heybe/history.db` | `HEYBE_HISTORY_DB` |
| Job logs | `~/.local/state/heybe/logs/` | `HEYBE_LOGS_DIR` |
| Job locks | `~/.local/state/heybe/locks/` | derived from state dir |
| Cache | `~/.cache/heybe/` | `HEYBE_CACHE_DIR` |

`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` are
respected. Use `heybe config path --all` to inspect resolved paths.

## Precedence

1. CLI arguments
2. Environment variables (`HEYBE_*`)
3. TOML configuration
4. Built-in defaults

## Settings

```toml
[media]
concurrency = 2

[files]
concurrency = 2

[music]
library = "~/Music"
# cookie_file = "~/cookies.txt"
concurrency = 2
# device_path = "/Volumes/OpenSwim"
device_folder = "Heybe"

[notify]
discord_timeout = 10.0
ntfy_server = "https://ntfy.sh"
# ntfy_topic = "heybe-alerts"
ntfy_timeout = 10.0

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

| Key | Default | Environment override |
| --- | --- | --- |
| `media.concurrency` | `2` (1–32) | `HEYBE_MEDIA_CONCURRENCY` |
| `files.concurrency` | `2` (1–32) | `HEYBE_FILES_CONCURRENCY` |
| `music.library` | `~/Music` | `HEYBE_MUSIC_LIBRARY` |
| `music.cookie_file` | unset | `HEYBE_MUSIC_COOKIE_FILE` |
| `music.concurrency` | `2` (1–32) | `HEYBE_MUSIC_CONCURRENCY` |
| `music.device_path` | unset | `HEYBE_MUSIC_DEVICE_PATH` |
| `music.device_folder` | `Heybe` | `HEYBE_MUSIC_DEVICE_FOLDER` |
| `notify.discord_timeout` | `10.0` (seconds) | `HEYBE_NOTIFY_DISCORD_TIMEOUT` |
| `notify.ntfy_server` | `https://ntfy.sh` | `HEYBE_NOTIFY_NTFY_SERVER` |
| `notify.ntfy_topic` | unset | `HEYBE_NOTIFY_NTFY_TOPIC` |
| `notify.ntfy_timeout` | `10.0` (seconds) | `HEYBE_NOTIFY_NTFY_TIMEOUT` |
| `jobs.default_timeout` | `300` (seconds) | `HEYBE_JOBS_DEFAULT_TIMEOUT` |
| `jobs.history_retention_days` | `30` | `HEYBE_JOBS_HISTORY_RETENTION_DAYS` |
| `jobs.history_max_entries` | `1000` | `HEYBE_JOBS_HISTORY_MAX_ENTRIES` |
| `jobs.log_max_bytes` | `1048576` | `HEYBE_JOBS_LOG_MAX_BYTES` |
| `scripts.default_timeout` | `300` (seconds) | `HEYBE_SCRIPTS_DEFAULT_TIMEOUT` |
| `tools.ffmpeg` | PATH lookup | `HEYBE_TOOLS_FFMPEG` |
| `tools.ffprobe` | PATH lookup | `HEYBE_TOOLS_FFPROBE` |
| `tools.spotdl` | PATH lookup | `HEYBE_TOOLS_SPOTDL` |

Unknown keys are rejected. A copyable example is in
[examples/config.toml](https://github.com/giraycoskun/Heybe/blob/main/examples/config.toml).

## Global environment flags

| Variable | Effect |
| --- | --- |
| `HEYBE_JSON` | Enable JSON output |
| `HEYBE_VERBOSE` | Verbose diagnostics on stderr |
| `HEYBE_QUIET` | Suppress informational output |
| `HEYBE_NO_COLOR` / `NO_COLOR` | Disable colors |
| `HEYBE_NO_INPUT` | Never prompt or open the terminal UI |
| `HEYBE_DRY_RUN` | Preview side effects |
| `HEYBE_CONFIG` | Alternate `config.toml` path |
| `HEYBE_SHELL` | Shell for completion (`bash` or `zsh`) |

Boolean flags accept `1`, `true`, `yes` or `on`.

## Config commands

```bash
heybe config init                     # create config.toml and print available settings
heybe config init --jobs --scripts   # also create jobs.toml / scripts.toml
heybe config init --all --force      # initialize or overwrite all files
heybe config show                     # effective config as TOML
heybe config show --json              # effective config as JSON
heybe config set music.library ~/Music
heybe config set music.concurrency 3
heybe config set music.device_path /Volumes/OpenSwim
heybe config set music.device_folder Heybe
heybe config set files.concurrency 4
heybe config set notify.ntfy_server https://ntfy.example.com
heybe config set notify.ntfy_topic heybe-alerts
heybe config set notify.ntfy_timeout 10
heybe config set music.cookie_file ~/cookies.txt
heybe config set tools.ffmpeg /usr/local/bin/ffmpeg
heybe config set tools.ffprobe /usr/local/bin/ffprobe
heybe config set tools.spotdl /usr/local/bin/spotdl
heybe config set media.concurrency 4
heybe config set music.library ~/Music --dry-run
heybe config unset music.cookie_file
heybe config unset music.device_path
heybe config unset tools.spotdl
heybe config validate                 # validate config.toml
heybe config path                     # config file path
heybe config path --all               # all resolved paths
heybe config edit                     # open in $VISUAL / $EDITOR
```

Existing files are not overwritten unless `--force` is passed. After
initializing, `config init` prints the created paths and the available
configuration in syntax-highlighted TOML. `config edit` refuses to launch an
interactive editor with `--no-input` or `--json` (unless `--dry-run` previews
the command). Invalid TOML, unknown keys and bad values exit `2` with the
offending key in the error.

`config set KEY VALUE` accepts any dotted key from the settings table above,
validates the value with the same schema used at load time, creates
`config.toml` when needed, and writes atomically. `config unset KEY` removes a
setting so its built-in default or PATH lookup applies. Both commands support
`--dry-run`, `--json`, and `--config PATH`, and sensitive values such as
`music.cookie_file` and `notify.ntfy_topic` are redacted from output.
`config set` writes normalized TOML, so comments in an existing `config.toml`
are not preserved. Environment
variables still take precedence over values written to `config.toml`.

## Secrets and redaction

- Discord webhook URLs come from `HEYBE_DISCORD_WEBHOOK_URL` (preferred) or
  `DISCORD_WEBHOOK_URL`.
- Script `env` values can reference variables as `${NAME}`; resolved values are
  passed only to the child process.
- Sensitive option names and assignments, webhook URLs, authorization headers,
  bearer tokens, URL credentials and query-string secrets are masked in errors,
  logs, history, script/job configuration output and dry-run previews.
- `music.cookie_file` points to a Netscape `cookies.txt` exported for
  `https://music.youtube.com`; the path is passed to spotDL but masked in
  Heybe output and dry-run commands.
- `notify.ntfy_topic` acts as an ntfy publish/subscribe password and is masked
  in configuration output, provider status, and errors. ntfy server URLs must
  not include credentials.
- Keep literal credentials out of TOML files.

See [examples](https://github.com/giraycoskun/Heybe/tree/main/examples) for job
and script file examples. Module-specific commands are documented in
[Developer utilities](dev.md), [Media](media.md), [Music library](music.md),
[Filesystem](files.md), [System](system.md), [Notifications](notify.md),
[Custom scripts](scripts.md), [Scheduled jobs](jobs.md), and
[External tools](tools.md).
