"""Human-readable formatting helpers."""

from __future__ import annotations

from datetime import UTC, datetime

_UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")


def format_bytes(value: int | float) -> str:
    """Format a byte count using binary units."""

    amount = float(value)
    unit_index = 0
    while abs(amount) >= 1024 and unit_index < len(_UNITS) - 1:
        amount /= 1024
        unit_index += 1
    if unit_index == 0:
        return f"{int(amount)} B"
    return f"{amount:.1f} {_UNITS[unit_index]}"


def format_duration(seconds: float) -> str:
    """Format a duration in seconds for tables and summaries."""

    if seconds < 0:
        seconds = 0.0
    if seconds < 60:
        return f"{seconds:.2f}s"
    whole = int(seconds)
    if whole < 3600:
        minutes, secs = divmod(whole, 60)
        return f"{minutes}m {secs}s"
    hours, remainder = divmod(whole, 3600)
    minutes = remainder // 60
    return f"{hours}h {minutes}m"


def format_utc_display(value: datetime | str) -> str:
    """Render a UTC timestamp compactly for terminal display."""

    dt = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S")
