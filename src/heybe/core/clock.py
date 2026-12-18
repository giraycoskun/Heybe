"""UTC time helpers."""

from __future__ import annotations

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""

    return datetime.now(UTC)


def to_utc_iso(value: datetime | None = None) -> str:
    """Format a UTC timestamp consistently for storage and JSON."""

    dt = utc_now() if value is None else value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_utc_iso(value: str) -> datetime:
    """Parse a UTC ISO timestamp produced by :func:`to_utc_iso`."""

    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
