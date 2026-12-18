"""Discord webhook notification provider."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlparse

from heybe.core.errors import ConfigurationError, NotificationError, UsageError
from heybe.core.redaction import redact_text
from heybe.integrations.notifications import DeliveryResult

DISCORD_MESSAGE_LIMIT = 2000
WEBHOOK_ENV_NAMES = ("HEYBE_DISCORD_WEBHOOK_URL", "DISCORD_WEBHOOK_URL")


def validate_webhook_url(url: str) -> str:
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if (
        not cleaned
        or any(char.isspace() for char in cleaned)
        or parsed.scheme not in {"http", "https"}
        or not parsed.netloc
    ):
        raise ConfigurationError(
            "Discord webhook URL is invalid.",
            hint="Expected a URL like https://discord.com/api/webhooks/<id>/<token>.",
        )
    return cleaned


def resolve_webhook_url(env: Mapping[str, str]) -> str:
    for name in WEBHOOK_ENV_NAMES:
        value = env.get(name, "").strip()
        if value:
            return validate_webhook_url(value)
    raise ConfigurationError(
        "Discord webhook URL is not configured.",
        hint=(f"Set {' or '.join(WEBHOOK_ENV_NAMES)} to a Discord webhook URL."),
    )


def _default_client_factory(timeout: float) -> Any:
    import httpx

    return httpx.Client(timeout=timeout, follow_redirects=False)


def validate_message(message: str) -> str:
    if not message or not message.strip():
        raise UsageError("Notification message must not be empty.")
    if len(message) > DISCORD_MESSAGE_LIMIT:
        raise UsageError(
            f"Discord messages are limited to {DISCORD_MESSAGE_LIMIT} characters "
            f"(got {len(message)})."
        )
    return message


class DiscordProvider:
    """Send notifications through a Discord incoming webhook."""

    name = "discord"

    def __init__(
        self,
        webhook_url: str,
        *,
        timeout: float = 10.0,
        client_factory: Callable[[float], Any] | None = None,
    ) -> None:
        self._webhook_url = validate_webhook_url(webhook_url)
        self._timeout = timeout
        self._client_factory = client_factory or _default_client_factory

    def send(self, message: str) -> DeliveryResult:
        validate_message(message)
        import httpx

        try:
            with self._client_factory(self._timeout) as client:
                response = client.post(self._webhook_url, json={"content": message})
        except httpx.TimeoutException as exc:
            raise NotificationError(
                f"Discord webhook request timed out after {self._timeout:g}s.",
                hint="Check network connectivity or increase [notify] discord_timeout.",
            ) from exc
        except httpx.RequestError as exc:
            raise NotificationError(
                "Could not reach the Discord webhook.",
                hint="Check network connectivity and the configured webhook URL.",
            ) from exc

        status = int(response.status_code)
        if status in (200, 204):
            return DeliveryResult(
                provider=self.name,
                success=True,
                status_code=status,
            )
        body = redact_text((response.text or "").strip())[:300]
        if status == 429:
            retry_after = response.headers.get("Retry-After") or response.headers.get(
                "X-RateLimit-Reset-After"
            )
            detail = f" Retry after {retry_after} seconds." if retry_after else ""
            raise NotificationError(
                f"Discord rate-limited the notification (HTTP 429).{detail}",
                hint="Wait before retrying.",
            )
        message_text = f"Discord webhook failed with HTTP {status}."
        if body:
            message_text = f"{message_text} {body}"
        raise NotificationError(message_text)
