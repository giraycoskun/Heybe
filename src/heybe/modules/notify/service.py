"""Notification provider factory and business logic."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from heybe.core.errors import UsageError
from heybe.integrations.discord import (
    WEBHOOK_ENV_NAMES,
    DiscordProvider,
    resolve_webhook_url,
    validate_message,
)
from heybe.integrations.notifications import DeliveryResult, NotificationProvider

PROVIDER_NAMES = ("discord",)


def build_provider(
    name: str,
    env: Mapping[str, str],
    *,
    timeout: float = 10.0,
    client_factory: Callable[[float], Any] | None = None,
) -> NotificationProvider:
    """Create a notification provider by name."""

    if name == "discord":
        return DiscordProvider(
            resolve_webhook_url(env),
            timeout=timeout,
            client_factory=client_factory,
        )
    supported = ", ".join(PROVIDER_NAMES)
    raise UsageError(
        f"Unknown notification provider '{name}'.", hint=f"Available providers: {supported}."
    )


def provider_status(env: Mapping[str, str]) -> list[dict[str, Any]]:
    discord_configured = any(bool(env.get(key, "").strip()) for key in WEBHOOK_ENV_NAMES)
    return [
        {
            "name": "discord",
            "configured": discord_configured,
            "credential_env": list(WEBHOOK_ENV_NAMES),
        }
    ]


def send_notification(provider: NotificationProvider, message: str) -> DeliveryResult:
    return provider.send(message)


def validate_discord_dry_run(message: str) -> str:
    return validate_message(message)
