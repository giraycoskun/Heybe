# Notifications

Send notifications through configured providers and inspect credential status.
Discord is the current built-in provider.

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

## `notify providers`

```bash
heybe notify providers [--json]
```

List notification providers and whether their credential environment variables
are configured. JSON returns `providers` entries with `name`, `configured`, and
`credential_env`.

## `notify discord`

```bash
heybe notify discord MESSAGE [--dry-run] [--json]
```

Send a non-empty message of up to 2000 characters through the Discord webhook.
HTTP `200` and `204` responses count as delivered. HTTP `429` errors include the
reported retry delay when available; other HTTP failures include a redacted
response snippet. Requests time out after `[notify] discord_timeout` seconds.

- `--dry-run` validates the message and reports that nothing was sent.
- JSON success payload includes `provider`, `delivered`, `status_code`, and
  `dry_run`.

## Examples

```bash
heybe notify providers
heybe notify discord "Build finished" --dry-run
heybe notify discord "Build finished"
heybe --json notify discord "Deploy complete"
```

Missing credentials exit `2` with a hint naming the webhook environment
variables. Network, timeout, rate-limit, and webhook failures raise a
notification error without exposing the webhook URL. See
[Configuration](configuration.md) for timeout settings.
