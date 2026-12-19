# Troubleshooting

| Symptom | Cause and action |
| --- | --- |
| `Required executable '...' was not found` | Optional tool is not on `PATH`. Install it or set its path in `[tools]` or `HEYBE_TOOLS_*`; check with `heybe tools doctor`. |
| `Output file already exists` | Pass `--overwrite` or choose another `--output` path. Heybe never overwrites media outputs by default. |
| Music library does not exist | Create the folder or set `music.library` with `heybe config set music.library PATH`, `HEYBE_MUSIC_LIBRARY`, or `--library`. `music create` creates the library when needed. |
| Playlist folder already exists | Approve overwriting when prompted, pass `--overwrite` to replace it and its contents, or update it with `heybe music sync NAME`. Non-interactive runs without `--overwrite` leave it untouched. |
| Cookie file does not exist | Export a Netscape `cookies.txt` from `https://music.youtube.com` and set `music.cookie_file` with `heybe config set music.cookie_file PATH`, `HEYBE_MUSIC_COOKIE_FILE`, or `--cookie-file`. |
| `spotDL exited with code ...` | Check `heybe tools doctor`, refresh the YouTube Music cookie file, and verify network access. Use `heybe music sync-all --dry-run --verbose` to inspect commands. |
| Configuration error | Run `heybe config validate`; the error names the file and offending key. Use `heybe config set KEY VALUE` to fix a value, or `heybe config unset KEY` to reset it. Missing config files use defaults. |
| `config edit` refuses to run | Set `$VISUAL` or `$EDITOR`; `--no-input` and `--json` block interactive editors (use `--dry-run` to preview). |
| Discord webhook not configured | Export `HEYBE_DISCORD_WEBHOOK_URL` or `DISCORD_WEBHOOK_URL`. Use `--dry-run` to preview, `heybe notify providers` to check status. |
| Discord HTTP 429 | Webhook is rate-limited; wait for the retry delay reported in the error. |
| ntfy topic not configured | Set `notify.ntfy_topic` with `heybe config set notify.ntfy_topic TOPIC` or export `HEYBE_NOTIFY_NTFY_TOPIC`; check `heybe notify providers`. |
| ntfy server rejected | Use an `http://` or `https://` base URL without credentials, query strings, or fragments in `notify.ntfy_server` / `HEYBE_NOTIFY_NTFY_SERVER`. |
| `--notify` ended with a warning | The task completed but the ntfy request failed; the original task exit code is preserved. Check the server, topic, and network, or run `heybe notify ntfy "test"` to diagnose. |
| Music device path does not exist | Connect the Shokz/MP3 device in MP3 mode and check its mount path. Update `music.device_path` or pass `--device PATH`; sync never creates a missing mount root. |
| Device sync folder overlaps library | Choose a mount root outside the music library or change `music.device_folder` / `--device-folder`. |
| `--delete` refuses to prune the device folder | No `.spotdl` playlist folders were found or the library scan was incomplete. Check `music.library`, permissions, symlinked library directories, and root-level `.spotdl` files before retrying. |
| Device sync symlink error | Replace symlinks inside the managed device folder with real folders/files. Use real playlist folders in the music library; symlinked source audio files are skipped. |
| Device sync permission error | Ensure playlist folders are readable/executable and the managed device folder is writable/executable. Unreadable metadata during discovery is reported as a scan failure; `--delete` refuses incomplete scans. |
| Device sync rereads unchanged files | Make sure the managed device folder allows writing the hidden `.heybe-sync-cache.json` cache. A missing, corrupt, or read-only cache only reduces performance; delete the cache file to rebuild it. |
| Could not detect shell for completion | Set `HEYBE_SHELL=bash` or `HEYBE_SHELL=zsh` before running `--show-completion` or `--install-completion`. |
| `Scheduling is not supported on platform` | Only Linux (systemd) and macOS (launchd) are supported; `HEYBE_SCHEDULER_BACKEND` is intended for testing. |
| `systemctl` fails with user bus error | No user systemd manager in this environment (some containers/WSL). Run in a normal user session. |
| launchd `bootstrap` fails | LaunchAgents need a logged-in macOS GUI session for `gui/<uid>`. |
| Timers do not run while logged out | On Linux enable lingering once: `loginctl enable-linger "$USER"`. Launchd agents require login. |
| Job skipped with overlap message | Another execution holds the per-job lock; wait for it or adjust the schedule. |
| Job timed out | Increase `timeout` or `[jobs] default_timeout`; inspect `heybe jobs logs NAME`. |
| Old history or logs remain | Retention runs after job executions; check `[jobs] history_retention_days`, `history_max_entries` and `log_max_bytes`. |
| MkDocs build warnings or failures | Run `uv run mkdocs build --strict` and fix broken internal links or config in `mkdocs.yml`. |
