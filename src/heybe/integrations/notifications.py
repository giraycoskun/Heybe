"""Notification provider interface shared by integrations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class DeliveryResult:
    provider: str
    success: bool
    status_code: int | None = None
    detail: str | None = None
    dry_run: bool = False


class NotificationProvider(Protocol):
    name: str

    def send(self, message: str) -> DeliveryResult: ...
