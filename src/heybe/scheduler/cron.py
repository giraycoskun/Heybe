"""Parsing and backend mapping for a small, explicit five-field cron subset."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from heybe.core.errors import UsageError

WEEKDAY_NAMES = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
_WEEKDAY_LOOKUP = {
    "SUN": 0,
    "MON": 1,
    "TUE": 2,
    "WED": 3,
    "THU": 4,
    "FRI": 5,
    "SAT": 6,
}
_VALID_MINUTE_STEPS = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30)
_SUPPORTED_FORMS = (
    "minute intervals ('*/N * * * *' where N evenly divides 60), "
    "daily ('M H * * *'), and weekly ('M H * * D')"
)


@dataclass(frozen=True)
class CronSchedule:
    """Validated schedule restricted to daily, weekly, and minute intervals."""

    kind: str
    expression: str
    step: int | None = None
    minute: int | None = None
    hour: int | None = None
    weekday: int | None = None

    @classmethod
    def parse(cls, expression: str) -> CronSchedule:
        if not isinstance(expression, str) or not expression.strip():
            raise UsageError("Schedule must be a non-empty five-field cron expression.")
        cleaned = " ".join(expression.split())
        parts = cleaned.split(" ")
        if len(parts) != 5:
            raise UsageError(
                f"Unsupported schedule '{expression}': expected exactly 5 cron fields.",
                hint=f"Supported schedules: {_SUPPORTED_FORMS}.",
            )
        minute_field, hour_field, dom_field, month_field, dow_field = parts

        if hour_field == "*" and dom_field == "*" and month_field == "*" and dow_field == "*":
            if minute_field == "*":
                return cls(kind="interval", expression="* * * * *", step=1)
            if minute_field.startswith("*/"):
                raw_step = minute_field[2:]
                if not raw_step.isdigit():
                    raise UsageError(
                        f"Unsupported minute interval '{minute_field}'.",
                        hint=(
                            "Use '*/N * * * *' where N is one of: "
                            + ", ".join(str(value) for value in _VALID_MINUTE_STEPS)
                            + "."
                        ),
                    )
                step = int(raw_step)
                if step not in _VALID_MINUTE_STEPS:
                    raise UsageError(
                        f"Unsupported minute interval '*/{step}': N must evenly divide 60.",
                        hint=(
                            "Use one of: "
                            + ", ".join(str(value) for value in _VALID_MINUTE_STEPS)
                            + "."
                        ),
                    )
                return cls(
                    kind="interval",
                    expression=f"*/{step} * * * *",
                    step=step,
                )
            if minute_field != "*/0" and minute_field.isdigit():
                raise UsageError(
                    f"Unsupported schedule '{expression}': hourly schedules are not supported.",
                    hint=f"Supported schedules: {_SUPPORTED_FORMS}.",
                )

        if dom_field != "*" or month_field != "*":
            raise UsageError(
                f"Unsupported schedule '{expression}': day-of-month and month restrictions are not supported.",
                hint=f"Supported schedules: {_SUPPORTED_FORMS}.",
            )

        minute = _parse_number(minute_field, "Minute", 0, 59, expression)
        hour = _parse_number(hour_field, "Hour", 0, 23, expression)
        if dow_field == "*":
            return cls(
                kind="daily",
                expression=f"{minute} {hour} * * *",
                minute=minute,
                hour=hour,
            )

        weekday = _parse_weekday(dow_field, expression)
        return cls(
            kind="weekly",
            expression=f"{minute} {hour} * * {weekday}",
            minute=minute,
            hour=hour,
            weekday=weekday,
        )

    @property
    def step_minutes(self) -> int | None:
        return self.step if self.kind == "interval" else None

    def describe(self) -> str:
        if self.kind == "interval":
            if self.step == 1:
                return "Every minute"
            return f"Every {self.step} minutes"
        assert self.minute is not None and self.hour is not None
        if self.kind == "daily":
            return f"Daily at {self.hour:02d}:{self.minute:02d}"
        assert self.weekday is not None
        return f"Weekly on {WEEKDAY_NAMES[self.weekday]} at {self.hour:02d}:{self.minute:02d}"

    def validate_for_backend(self, backend_name: str) -> None:
        if backend_name not in {"systemd", "launchd"}:
            raise UsageError(f"Unknown scheduler backend '{backend_name}'.")
        if self.kind == "interval":
            assert self.step is not None
            if 60 % self.step != 0:
                raise UsageError(
                    f"Minute interval '{self.expression}' is not supported by {backend_name}."
                )
        elif self.kind == "daily":
            if self.minute is None or self.hour is None:
                raise UsageError(f"Invalid daily schedule '{self.expression}'.")
        elif self.kind == "weekly":
            if self.minute is None or self.hour is None or self.weekday is None:
                raise UsageError(f"Invalid weekly schedule '{self.expression}'.")
        else:
            raise UsageError(f"Unsupported schedule kind '{self.kind}'.")

    def to_systemd_on_calendar(self) -> str:
        if self.kind == "interval":
            assert self.step is not None
            if self.step == 1:
                return "*-*-* *:*:00"
            return f"*-*-* *:00/{self.step}:00"
        assert self.minute is not None and self.hour is not None
        if self.kind == "daily":
            return f"*-*-* {self.hour:02d}:{self.minute:02d}:00"
        assert self.weekday is not None
        return f"{WEEKDAY_NAMES[self.weekday]} *-*-* {self.hour:02d}:{self.minute:02d}:00"

    def to_launchd_schedule(self) -> dict[str, Any]:
        if self.kind == "interval":
            assert self.step is not None
            return {"StartInterval": self.step * 60}
        assert self.minute is not None and self.hour is not None
        calendar: dict[str, int] = {
            "Hour": self.hour,
            "Minute": self.minute,
        }
        if self.kind == "weekly":
            assert self.weekday is not None
            # launchd uses 0-6 for Sunday-Saturday (0 and 7 are Sunday).
            calendar = {"Weekday": self.weekday, **calendar}
        return {"StartCalendarInterval": calendar}


def _parse_number(raw: str, label: str, minimum: int, maximum: int, expression: str) -> int:
    if not raw.isdigit():
        raise UsageError(
            f"Unsupported schedule '{expression}': {label.lower()} field '{raw}' is not supported.",
            hint=f"Supported schedules: {_SUPPORTED_FORMS}.",
        )
    value = int(raw)
    if value < minimum or value > maximum:
        raise UsageError(
            f"Invalid schedule '{expression}': {label.lower()} must be between {minimum} and {maximum}.",
        )
    return value


def _parse_weekday(raw: str, expression: str) -> int:
    upper = raw.upper()
    if upper in _WEEKDAY_LOOKUP:
        return _WEEKDAY_LOOKUP[upper]
    if not raw.isdigit():
        raise UsageError(
            f"Unsupported schedule '{expression}': weekday '{raw}' is not supported.",
            hint="Use a single day number 0-7 (0/7 = Sunday) or Sun..Sat.",
        )
    value = int(raw)
    if value < 0 or value > 7:
        raise UsageError(
            f"Invalid schedule '{expression}': weekday must be between 0 and 7 (0 or 7 = Sunday)."
        )
    return 0 if value == 7 else value
