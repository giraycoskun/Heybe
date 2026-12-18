# Filesystem utilities

Read-only filesystem inspection. Heybe never deletes, moves, or modifies files
from these commands. Each command supports `--json` for machine-readable
output.

## `files largest`

```bash
heybe files largest PATH [--limit N] [--notify] [--json]
```

Recursively scan `PATH` and list the largest regular files in descending size
order. `--limit` / `-n` defaults to `20` and must be at least `1`. Use
`--verbose` for scanned-file and byte totals. `PATH` can be a directory or a
single file.

JSON output includes `path`, `limit`, `files` (`path` and `size_bytes`),
`total_scanned`, `total_bytes`, and `skipped`.

## `files duplicates`

```bash
heybe files duplicates PATH [--concurrency N] [--notify] [--json]
```

Find duplicate files beneath `PATH`. Candidates are grouped by file size first
to avoid hashing unique sizes, then hashed with SHA-256. Candidate hashing runs
in bounded parallel workers (`--concurrency` / `-j`, `1`–`32`; defaults to
`files.concurrency`, `2`), and results remain in deterministic size/path order.
Symlinks are skipped and unreadable entries are counted as skipped.

JSON output includes `path`, `concurrency`, `groups` (`size_bytes`, `sha256`,
and `files`), `total_scanned`, `skipped`, `duplicate_groups`,
`duplicate_files`, and `reclaimable_bytes`. Use `--verbose` for a summary of
reclaimable space.

## `files checksum`

```bash
heybe files checksum FILE [--algorithm ALGO] [--notify] [--json]
```

Compute a checksum for one file using a streaming read (1 MiB chunks).
`--algorithm` / `-a` defaults to `sha256`; any algorithm supported by Python's
`hashlib` is accepted, such as `sha1` or `md5`.

Human output uses `digest  path`. JSON includes `path`, `algorithm`, `digest`,
and `size_bytes`.

## Progress

`files largest` and `files duplicates` show an indeterminate progress bar with
elapsed time while scanning and hashing; duplicate hashing switches to a
completed/total candidate count once file sizes are grouped. `files checksum`
shows byte progress and transfer speed for large files. Bars render on stderr
and are hidden for `--json`, `--quiet`, `--no-color`, and non-TTY sessions.
All three commands accept `--notify` (default `false`) to send an ntfy
completion notification; see [Notifications](notify.md).

## Examples

```bash
heybe files largest ~/Downloads --limit 20
heybe files duplicates ~/Downloads --json
heybe files checksum archive.tar.gz
heybe files checksum archive.tar.gz --algorithm sha1
```
