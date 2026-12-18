# Custom scripts

Register existing local scripts with explicit interpreters and argument lists,
then run them through Heybe without invoking a shell. Removing a registration
never deletes or modifies the original script file.

Registrations are stored in `~/.config/heybe/scripts.toml` (override with
`HEYBE_SCRIPTS_FILE` or create it with `heybe config init --scripts`).

## `scripts add`

```bash
heybe scripts add NAME PATH [OPTIONS]
```

| Option | Description | Default |
| --- | --- | --- |
| `--description`, `-d TEXT` | Short description | `""` |
| `--interpreter`, `-i EXE` | Interpreter executable, e.g. `python3` or `bash` | inferred from extension/executable bit |
| `--working-dir PATH` | Existing directory to run from | current directory |
| `--env KEY=VALUE` | Repeatable environment entry; values may reference `${VAR}` | none |
| `--timeout SECONDS` | Timeout from `1` to `86400` | `scripts.default_timeout` (`300`) |
| `--force` | Replace an existing registration with the same name | `false` |

Script names start with a letter or digit and contain only letters, digits,
dots, underscores, and hyphens. `PATH` must be an existing file. If no
interpreter is given, Heybe infers `python3` for `.py` and `bash` for `.sh`;
otherwise the file must be directly executable. `--dry-run` previews the
registration without writing `scripts.toml`.

Environment references such as `MODE=${DEPLOY_MODE}` are resolved from the
current environment at run time; missing variables produce a clear error.
Registered environment keys and values follow the same redaction rules as other
sensitive configuration output.

## `scripts list` and `scripts show`

```bash
heybe scripts list [--json]
heybe scripts show NAME [--json]
```

List registrations or show one script's description, path, interpreter, working
directory, environment, and effective timeout. `list` returns `scripts`; `show`
returns `script`.

## `scripts remove`

```bash
heybe scripts remove NAME [--dry-run] [--json]
```

Remove the registration and leave the original file untouched. `--dry-run`
reports what would be removed.

## `scripts run`

```bash
heybe scripts run NAME [--timeout SECONDS] [--notify] [-- ARGS...]
```

Run a registered script with an explicit argument list. Arguments after `--` are
forwarded to the script. `--timeout` overrides the script timeout for this run;
it defaults to the script's configured timeout or `scripts.default_timeout`
(`300` seconds). `--dry-run`, `--json`, and `--notify` default to `false`.
Human runs stream stdout/stderr and show a progress indicator on stderr while
the script runs; JSON returns `script`, redacted `command`, `cwd`, `timeout`,
`env_keys`, `dry_run`, `exit_code`, `timed_out`, `cancelled`,
`duration_seconds`, and redacted `stdout`/`stderr`. Progress is hidden for
`--json`, `--quiet`, `--dry-run`, `--no-color`, and non-TTY output. Add
`--notify` to send an ntfy completion notification with the script name and
result; see [Notifications](notify.md).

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

If the timeout comes from `[scripts] default_timeout` (`300` seconds by default;
environment override `HEYBE_SCRIPTS_DEFAULT_TIMEOUT`), update it in
[Configuration](configuration.md). A child script's non-zero exit code is
propagated when available. `--dry-run` previews the command, working directory,
environment keys, and timeout without executing it.
