"""Business logic for developer utilities."""

from __future__ import annotations

import base64
import binascii
import json
import secrets
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from heybe.core.clock import to_utc_iso, utc_now
from heybe.core.errors import NotFoundError, UsageError

MAX_SECRET_BYTES = 1024
MAX_UUID_COUNT = 1000


def generate_secret(nbytes: int = 32) -> str:
    """Generate a cryptographically secure hex secret."""

    if nbytes < 1 or nbytes > MAX_SECRET_BYTES:
        raise UsageError(f"--bytes must be between 1 and {MAX_SECRET_BYTES}.")
    return secrets.token_hex(nbytes)


def generate_uuids(count: int = 1) -> list[str]:
    """Generate one or more random UUIDv4 values."""

    if count < 1 or count > MAX_UUID_COUNT:
        raise UsageError(f"--count must be between 1 and {MAX_UUID_COUNT}.")
    return [str(uuid.uuid4()) for _ in range(count)]


def timestamp_payload(now: datetime | None = None) -> dict[str, Any]:
    """Build a structured timestamp payload using UTC internally."""

    current = utc_now() if now is None else now
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    current = current.astimezone(UTC)
    local = current.astimezone()
    return {
        "unix": int(current.timestamp()),
        "milliseconds": int(current.timestamp() * 1000),
        "iso": to_utc_iso(current),
        "local": local.isoformat(),
    }


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"Unsupported JSON constant: {value}")


def format_json(text: str, *, indent: int = 2, sort_keys: bool = False) -> str:
    """Pretty-print JSON while rejecting NaN/Infinity constants."""

    if indent < 0 or indent > 16:
        raise UsageError("--indent must be between 0 and 16.")
    try:
        data = json.loads(text, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise UsageError(
            f"Invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})."
        ) from exc
    except ValueError as exc:
        raise UsageError(f"Invalid JSON: {exc}.") from exc
    return json.dumps(
        data,
        indent=indent if indent > 0 else None,
        sort_keys=sort_keys,
        ensure_ascii=False,
        allow_nan=False,
    )


def load_input_text(source: str | None) -> tuple[str, str]:
    """Read text from a file path, or from stdin when source is None or '-'."""

    if source is None or source == "-":
        if source is None and sys.stdin.isatty():
            raise UsageError(
                "Provide a file path or pipe input on stdin.",
                hint="Use '-' explicitly to read from stdin in a terminal.",
            )
        return sys.stdin.read(), "<stdin>"
    path = Path(source).expanduser()
    if not path.exists():
        raise NotFoundError(f"Input file does not exist: {path}")
    if not path.is_file():
        raise UsageError(f"Input path is not a file: {path}")
    try:
        return path.read_text(encoding="utf-8"), str(path)
    except UnicodeDecodeError as exc:
        raise UsageError(f"Input file is not valid UTF-8: {path}") from exc
    except OSError as exc:
        raise UsageError(f"Could not read input file {path}: {exc}") from exc


def read_text_argument(text: str | None) -> str:
    """Return a literal text argument or read text from stdin."""

    if text is not None and text != "-":
        return text
    if text is None and sys.stdin.isatty():
        raise UsageError(
            "TEXT is required, or pipe the value on stdin.",
            hint="Pass '-' to read from stdin in a terminal.",
        )
    return sys.stdin.read()


def encode_base64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def decode_base64(value: str) -> str:
    cleaned = "".join(value.split())
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UsageError("Invalid base64 input.") from exc
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UsageError("Decoded base64 data is not valid UTF-8 text.") from exc
