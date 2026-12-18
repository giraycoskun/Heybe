# System

Inspect disk, memory, and overall machine information. Each command supports
`--json` for structured output.

## `system disk`

```bash
heybe system disk [PATH] [--json]
```

Show disk usage for all mounted filesystems, or usage for a specific `PATH`.
Human output is a table with mountpoint, device, filesystem, size, used, free,
and use percentage. JSON returns `{"partitions": [...]}` where each entry
includes `mountpoint`, `device`, `fstype`, `total_bytes`, `used_bytes`,
`free_bytes`, and `percent`. A missing path exits `1`.

## `system memory`

```bash
heybe system memory [--json]
```

Show RAM and swap usage. Human output includes total, used, available or free
bytes, and use percentage. JSON returns `memory` and `swap` objects with
`total_bytes`, `used_bytes`, `free_bytes`, `percent`, plus `available_bytes` for
RAM.

## `system report`

```bash
heybe system report [--json]
```

Show a combined machine overview: hostname, platform and kernel details,
Python version, Heybe version, CPU core counts, load average, uptime, memory,
and root/home filesystem disk usage. JSON returns the same structured sections
under `hostname`, `platform`, `python`, `heybe`, `cpu`, `memory`, `disk`, and
`uptime_seconds`.

## Examples

```bash
heybe system disk
heybe system disk /var
heybe system memory --json
heybe system report
heybe --json system report
```
