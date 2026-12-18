# Developer utilities

Local helpers for secrets, identifiers, timestamps, JSON, and base64. These
commands use Python's standard library and do not call external tools.

## `dev secret`

```bash
heybe dev secret [--bytes N] [--json]
```

Generate a cryptographically secure random value as hexadecimal text.
`--bytes` / `-b` defaults to `32` and accepts `1`–`1024`. JSON output contains
`secret`, `bytes`, and `encoding`. Generated secrets are not written to logs or
history.

## `dev uuid`

```bash
heybe dev uuid [--count N] [--json]
```

Generate UUIDv4 values. `--count` / `-n` defaults to `1` and accepts `1`–`1000`.
JSON output returns a `uuids` list.

## `dev timestamp`

```bash
heybe dev timestamp [--json]
```

Show the current UTC ISO 8601 timestamp and Unix epoch seconds. JSON keys are
`iso` and `unix`.

## `dev json format`

```bash
heybe dev json format [FILE] [--indent N] [--sort-keys]
```

Format JSON from `FILE`, or read stdin when `FILE` is omitted or set to `-`.
`--indent` accepts `0`–`16` spaces (default `2`; `0` produces compact JSON).
`--sort-keys` sorts object keys recursively. The formatted JSON is written to
stdout.

```bash
heybe dev json format data.json --sort-keys
cat data.json | heybe dev json format --indent 0
```

## `dev base64`

```bash
heybe dev base64 encode [TEXT]
heybe dev base64 decode [TEXT]
```

Encode or decode UTF-8 text as base64. When `TEXT` is omitted or set to `-`, the
value is read from stdin. JSON output uses `encoded` or `decoded`.

```bash
heybe dev base64 encode "hello world"
heybe dev base64 decode "aGVsbG8gd29ybGQ="
printf 'hello world' | heybe dev base64 encode
```
