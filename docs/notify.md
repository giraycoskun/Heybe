# Notifications

Send notifications through Discord or ntfy, inspect provider status, and
optionally notify when a long-running task finishes. Both providers are
optional and never make requests during startup.

## Discord credentials

Set one of these environment variables:

```bash
export HEYBE_DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
# or
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
```

`HEYBE_DISCORD_WEBHOOK_URL` takes precedence. Webhook URLs are validated,
never printed, and masked in errors and configuration output. Requests use
`[notify] discord_timeout` (default `10.0` seconds; environment override
`HEYBE_NOTIFY_DISCORD_TIMEOUT`).

## ntfy configuration

Configure an ntfy server and topic in `config.toml`:

```toml
[notify]
ntfy_server = "https://ntfy.sh"
ntfy_topic = "heybe-alerts"
ntfy_timeout = 10.0
```

Or set them from the CLI:

```bash
heybe config set notify.ntfy_server https://ntfy.example.com
heybe config set notify.ntfy_topic heybe-alerts
heybe config set notify.ntfy_timeout 10
```

| Setting | Default | Environment override |
| --- | --- | --- |
| `notify.ntfy_server` | `https://ntfy.sh` | `HEYBE_NOTIFY_NTFY_SERVER` |
| `notify.ntfy_topic` | unset | `HEYBE_NOTIFY_NTFY_TOPIC` |
| `notify.ntfy_timeout` | `10.0` seconds | `HEYBE_NOTIFY_NTFY_TIMEOUT` |

`ntfy_server` accepts an `http://` or `https://` base URL for ntfy.sh or a
self-hosted server, including an optional path prefix. Trailing slashes are
normalized; embedded credentials, query strings, and fragments are rejected.
`ntfy_topic` must be 1–64 characters using letters, digits, `_`, or `-`.
Treat the topic as a password because anyone who knows it can subscribe or
publish; it is redacted from configuration output, errors, and provider status.

## `notify providers`

```bash
heybe notify providers [--json]
```

List notification providers and whether their required configuration is
present. JSON returns `providers` entries with `name`, `configured`, and
`credential_env`. The ntfy entry reports `configured: true` when
`notify.ntfy_topic` is set and lists `HEYBE_NOTIFY_NTFY_TOPIC` as its
environment override.

## `notify discord`

```bash
heybe notify discord MESSAGE [--dry-run] [--json]
```

Send a non-empty message of up to 2000 characters through the Discord webhook.
HTTP `200` and `204` responses count as delivered. HTTP `429` errors include the
reported retry delay when available; other HTTP failures include a redacted
response snippet. Requests time out after `[notify] discord_timeout` seconds.
`--dry-run` and `--json` default to `false`.

## `notify ntfy`

```bash
heybe notify ntfy MESSAGE [--title TITLE] [--dry-run] [--json]
```

Publish a notification through the configured ntfy server and topic. The
message must be non-empty and at most 4096 UTF-8 bytes; `--title` accepts up to
200 printable characters. Heybe sends a JSON publish request to the configured
server root with `topic`, `message`, and optional `title`. HTTP `2xx` responses
count as delivered; `429` errors include the retry delay when present.
`--dry-run` and `--json` default to `false`.

- `--dry-run` validates the message and title and reports that nothing was sent.
- JSON success payload includes `provider`, `delivered`, `status_code`, and
  `dry_run`.
- Missing or invalid ntfy configuration exits `2` with a hint naming the
  setting to fix. Network, timeout, and HTTP failures exit `1` without exposing
  the topic or server credentials.

## Task completion notifications

Add `--notify` to these long-running commands to send an ntfy notification when
the task finishes:

- `media convert`, `media compress`, `media thumbnail`, `media subtitles extract`
- `music create`, `music sync`, `music sync-all`, `music sync-device`
- `scripts run`
- `jobs run`
- `files largest`, `files duplicates`, `files checksum`

```bash
heybe media convert video.mov --format mp4 --notify
heybe music sync-all --notify
heybe scripts run backup --notify
heybe files checksum archive.tar.gz --notify
```

Heybe validates `notify.ntfy_server` and `notify.ntfy_topic` before starting the
task, so a missing topic fails immediately with exit code `2` instead of after
the work completes. On completion it sends a title of `Heybe task finished`,
`Heybe task failed`, or `Heybe task cancelled` with the operation, elapsed
duration, and failing exit code when applicable. `--json` task output remains
machine-readable. If the notification request fails after the task completes,
Heybe prints a warning on stderr and preserves the task's original exit code.
`--dry-run` skips completion notifications.

The Terminal UI shows `--notify` as a checkbox for commands that support it.

## Examples

```bash
heybe notify providers
heybe notify discord "Build finished" --dry-run
heybe notify ntfy "Build finished" --title "CI" --dry-run
heybe --json notify ntfy "Deploy complete" --title "Deploy"
heybe --json notify discord "Deploy complete"
heybe music sync-all --notify
```
