"""Notification provider factory and business logic."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from heybe.core.errors import UsageError
from heybe.core.redaction import redact_text
from heybe.integrations.discord import (
    WEBHOOK_ENV_NAMES,
    DiscordProvider,
    resolve_webhook_url,
    validate_message,
)
from heybe.integrations.notifications import DeliveryResult, NotificationProvider
from heybe.integrations.ntfy import (
    NtfyProvider,
    resolve_ntfy_config,
    resolve_ntfy_topic,
    validate_ntfy_message,
    validate_ntfy_title,
)

PROVIDER_NAMES = ("discord", "ntfy")


@dataclass(frozen=True)
class TaskNotificationConfig:
    server: str
    topic: str
    timeout: float


def build_provider(
    name: str,
    env: Mapping[str, str],
    *,
    timeout: float = 10.0,
    client_factory: Callable[[float], Any] | None = None,
    ntfy_server: str | None = None,
    ntfy_topic: str | None = None,
    ntfy_title: str | None = None,
) -> NotificationProvider:
    """Create a notification provider by name."""

    if name == "discord":
        return DiscordProvider(
            resolve_webhook_url(env),
            timeout=timeout,
            client_factory=client_factory,
        )
    if name == "ntfy":
        server, topic = resolve_ntfy_config(env, server=ntfy_server, topic=ntfy_topic)
        return NtfyProvider(
            server,
            topic,
            timeout=timeout,
            title=ntfy_title,
            client_factory=client_factory,
        )
    supported = ", ".join(PROVIDER_NAMES)
    raise UsageError(
        f"Unknown notification provider '{name}'.", hint=f"Available providers: {supported}."
    )


def provider_status(
    env: Mapping[str, str],
    *,
    ntfy_topic: str | None = None,
) -> list[dict[str, Any]]:
    discord_configured = any(bool(env.get(key, "").strip()) for key in WEBHOOK_ENV_NAMES)
    raw_topic = ntfy_topic if ntfy_topic is not None else env.get("HEYBE_NOTIFY_NTFY_TOPIC")
    ntfy_configured = bool(raw_topic and str(raw_topic).strip())
    return [
        {
            "name": "discord",
            "configured": discord_configured,
            "credential_env": list(WEBHOOK_ENV_NAMES),
        },
        {
            "name": "ntfy",
            "configured": ntfy_configured,
            "credential_env": ["HEYBE_NOTIFY_NTFY_TOPIC"],
        },
    ]


def send_notification(provider: NotificationProvider, message: str) -> DeliveryResult:
    return provider.send(message)


def validate_discord_dry_run(message: str) -> str:
    return validate_message(message)


def validate_ntfy_dry_run(message: str, title: str | None = None) -> tuple[str, str | None]:
    return validate_ntfy_message(message), validate_ntfy_title(title)


def prepare_task_notification(settings: Any) -> TaskNotificationConfig:
    server = str(settings.ntfy_server)
    topic = resolve_ntfy_topic(settings.ntfy_topic)
    return TaskNotificationConfig(
        server=server,
        topic=topic,
        timeout=float(settings.ntfy_timeout),
    )


def send_task_completion_notification(
    config: TaskNotificationConfig,
    *,
    task: str,
    exit_code: int,
    duration_seconds: float,
    client_factory: Callable[[float], Any] | None = None,
) -> DeliveryResult:
    if exit_code == 0:
        title = "Heybe task finished"
        status = "finished successfully"
    elif exit_code == 130:
        title = "Heybe task cancelled"
        status = "was cancelled"
    else:
        title = "Heybe task failed"
        status = f"failed with exit code {exit_code}"
    message = redact_text(f"Heybe {task} {status} in {duration_seconds:.1f}s.")
    provider = NtfyProvider(
        config.server,
        config.topic,
        timeout=config.timeout,
        title=title,
        client_factory=client_factory,
    )
    return provider.send(message)
