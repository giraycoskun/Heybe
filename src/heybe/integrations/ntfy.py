"""ntfy push notification provider."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlparse

from heybe.core.errors import ConfigurationError, NotificationError, UsageError
from heybe.core.redaction import REDACTED, redact_text
from heybe.integrations.notifications import DeliveryResult

NTFY_DEFAULT_SERVER = "https://ntfy.sh"
NTFY_MESSAGE_LIMIT_BYTES = 4096
NTFY_TITLE_LIMIT = 200
NTFY_TOPIC_LENGTH = 64
_NTFY_TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def validate_ntfy_server(server: str) -> str:
    cleaned = server.strip().rstrip("/")
    if not cleaned or any(char.isspace() or ord(char) < 32 for char in cleaned):
        raise ConfigurationError(
            "ntfy server URL is invalid.",
            hint="Set [notify] ntfy_server or HEYBE_NOTIFY_NTFY_SERVER to an http:// or https:// URL.",
        )
    parsed = urlparse(cleaned)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ConfigurationError(
            "ntfy server URL is invalid.",
            hint="Use an http:// or https:// server URL without credentials, query or fragment.",
        )
    return cleaned


def validate_ntfy_topic(topic: str) -> str:
    cleaned = topic.strip()
    if not _NTFY_TOPIC_RE.fullmatch(cleaned):
        raise ConfigurationError(
            "ntfy topic is invalid.",
            hint=f"Use 1-{NTFY_TOPIC_LENGTH} characters: letters, digits, '_' or '-'.",
        )
    return cleaned


def resolve_ntfy_topic(topic: str | None) -> str:
    if topic is None or not str(topic).strip():
        raise ConfigurationError(
            "ntfy topic is not configured.",
            hint="Set [notify] ntfy_topic or HEYBE_NOTIFY_NTFY_TOPIC.",
        )
    return validate_ntfy_topic(str(topic))


def validate_ntfy_title(title: str | None) -> str | None:
    if title is None:
        return None
    cleaned = title.strip()
    if not cleaned:
        raise UsageError("Notification title must not be empty.")
    if len(cleaned) > NTFY_TITLE_LIMIT:
        raise UsageError(f"Notification title is limited to {NTFY_TITLE_LIMIT} characters.")
    if any(ord(char) < 32 or ord(char) == 127 for char in cleaned):
        raise UsageError("Notification title must not contain control characters.")
    return cleaned


def validate_ntfy_message(message: str) -> str:
    if not message or not message.strip():
        raise UsageError("Notification message must not be empty.")
    if "\x00" in message:
        raise UsageError("Notification message must not contain null bytes.")
    if len(message.encode("utf-8")) > NTFY_MESSAGE_LIMIT_BYTES:
        raise UsageError(f"ntfy messages are limited to {NTFY_MESSAGE_LIMIT_BYTES} UTF-8 bytes.")
    return message


def _default_client_factory(timeout: float) -> Any:
    import httpx

    return httpx.Client(timeout=timeout, follow_redirects=False)


class NtfyProvider:
    """Send notifications through an ntfy server and topic."""

    name = "ntfy"

    def __init__(
        self,
        server: str = NTFY_DEFAULT_SERVER,
        topic: str | None = None,
        *,
        timeout: float = 10.0,
        title: str | None = None,
        client_factory: Callable[[float], Any] | None = None,
    ) -> None:
        self._server = validate_ntfy_server(server)
        self._topic = resolve_ntfy_topic(topic)
        if timeout <= 0:
            raise UsageError("Notification timeout must be greater than zero.")
        self._timeout = timeout
        self._title = validate_ntfy_title(title)
        self._client_factory = client_factory or _default_client_factory

    def send(self, message: str) -> DeliveryResult:
        validate_ntfy_message(message)
        payload: dict[str, Any] = {
            "topic": self._topic,
            "message": message,
        }
        if self._title is not None:
            payload["title"] = self._title

        import httpx

        url = f"{self._server}/"
        try:
            with self._client_factory(self._timeout) as client:
                response = client.post(url, json=payload)
        except httpx.TimeoutException as exc:
            raise NotificationError(
                f"ntfy request timed out after {self._timeout:g}s.",
                hint="Check network connectivity or increase [notify] ntfy_timeout.",
            ) from exc
        except httpx.RequestError as exc:
            raise NotificationError(
                "Could not reach the configured ntfy server.",
                hint="Check network connectivity and [notify] ntfy_server.",
            ) from exc

        status = int(response.status_code)
        if 200 <= status < 300:
            return DeliveryResult(
                provider=self.name,
                success=True,
                status_code=status,
            )
        raw_body = (response.text or "").strip()
        if len(self._topic) < 4:
            raw_body = raw_body.replace(self._topic, REDACTED)
        body = redact_text(raw_body, extra_secrets=[self._topic])[:300]
        if status == 429:
            retry_after = response.headers.get("Retry-After")
            detail = f" Retry after {retry_after} seconds." if retry_after else ""
            raise NotificationError(
                f"ntfy rate-limited the notification (HTTP 429).{detail}",
                hint="Wait before retrying.",
            )
        message_text = f"ntfy publish failed with HTTP {status}."
        if body:
            message_text = f"{message_text} {body}"
        raise NotificationError(message_text)


def resolve_ntfy_config(
    env: Mapping[str, str],
    *,
    server: str | None = None,
    topic: str | None = None,
) -> tuple[str, str]:
    raw_server = (
        server if server is not None else env.get("HEYBE_NOTIFY_NTFY_SERVER", NTFY_DEFAULT_SERVER)
    )
    raw_topic = topic if topic is not None else env.get("HEYBE_NOTIFY_NTFY_TOPIC")
    return validate_ntfy_server(raw_server), resolve_ntfy_topic(raw_topic)
