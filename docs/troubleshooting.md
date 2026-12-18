# Troubleshooting

| Symptom | Cause and action |
| --- | --- |
| `Required executable '...' was not found` | Optional tool is not on `PATH`. Install it or set its path in `[tools]` or `HEYBE_TOOLS_*`; check with `heybe tools doctor`. |
| `Output file already exists` | Pass `--overwrite` or choose another `--output` path. Heybe never overwrites media outputs by default. |
| Music library does not exist | Create the folder or set `music.library` with `heybe config set music.library PATH`, `HEYBE_MUSIC_LIBRARY`, or `--library`. `music create` creates the library when needed. |
| Playlist folder already exists | Update it with `heybe music sync NAME` or choose a different playlist name. |
| Cookie file does not exist | Export a Netscape `cookies.txt` from `https://music.youtube.com` and set `music.cookie_file` with `heybe config set music.cookie_file PATH`, `HEYBE_MUSIC_COOKIE_FILE`, or `--cookie-file`. |
| `spotDL exited with code ...` | Check `heybe tools doctor`, refresh the YouTube Music cookie file, and verify network access. Use `heybe music sync-all --dry-run --verbose` to inspect commands. |
| Configuration error | Run `heybe config validate`; the error names the file and offending key. Use `heybe config set KEY VALUE` to fix a value, or `heybe config unset KEY` to reset it. Missing config files use defaults. |
| `config edit` refuses to run | Set `$VISUAL` or `$EDITOR`; `--no-input` and `--json` block interactive editors (use `--dry-run` to preview). |
| Discord webhook not configured | Export `HEYBE_DISCORD_WEBHOOK_URL` or `DISCORD_WEBHOOK_URL`. Use `--dry-run` to preview, `heybe notify providers` to check status. |
| Discord HTTP 429 | Webhook is rate-limited; wait for the retry delay reported in the error. |
| ntfy topic not configured | Set `notify.ntfy_topic` with `heybe config set notify.ntfy_topic TOPIC` or export `HEYBE_NOTIFY_NTFY_TOPIC`; check `heybe notify providers`. |
| ntfy server rejected | Use an `http://` or `https://` base URL without credentials, query strings, or fragments in `notify.ntfy_server` / `HEYBE_NOTIFY_NTFY_SERVER`. |
| `--notify` ended with a warning | The task completed but the ntfy request failed; the original task exit code is preserved. Check the server, topic, and network, or run `heybe notify ntfy "test"` to diagnose. |
| Could not detect shell for completion | Set `HEYBE_SHELL=bash` or `HEYBE_SHELL=zsh` before running `--show-completion` or `--install-completion`. |
| `Scheduling is not supported on platform` | Only Linux (systemd) and macOS (launchd) are supported; `HEYBE_SCHEDULER_BACKEND` is intended for testing. |
| `systemctl` fails with user bus error | No user systemd manager in this environment (some containers/WSL). Run in a normal user session. |
| launchd `bootstrap` fails | LaunchAgents need a logged-in macOS GUI session for `gui/<uid>`. |
| Timers do not run while logged out | On Linux enable lingering once: `loginctl enable-linger "$USER"`. Launchd agents require login. |
| Job skipped with overlap message | Another execution holds the per-job lock; wait for it or adjust the schedule. |
| Job timed out | Increase `timeout` or `[jobs] default_timeout`; inspect `heybe jobs logs NAME`. |
| Old history or logs remain | Retention runs after job executions; check `[jobs] history_retention_days`, `history_max_entries` and `log_max_bytes`. |
| MkDocs build warnings or failures | Run `uv run mkdocs build --strict` and fix broken internal links or config in `mkdocs.yml`. |
