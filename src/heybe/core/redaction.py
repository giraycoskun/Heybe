"""Helpers for redacting credentials and sensitive values."""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

REDACTED = "***"

_SENSITIVE_TOKEN = (
    r"(?:pass(?:word|wd)?|secret|token|api[_-]?key|access[_-]?key|"
    r"auth(?:orization)?|credential|cookie|webhook(?:[_-]?url)?|"
    r"ntfy[_-]?topic|private[_-]?key|session)"
)

_SENSITIVE_KEY_RE = re.compile(rf"(?i)(?:^|[^a-z])(?:{_SENSITIVE_TOKEN})(?:$|[^a-z])")

_ANY_WEBHOOK_URL_RE = re.compile(
    r"https?://[^\s\"'<>]*/webhooks?/[^\s\"'<>]+",
    re.IGNORECASE,
)

_DISCORD_WEBHOOK_URL_RE = re.compile(
    r"https?://(?:[a-z0-9-]+\.)?discord(?:app)?\.com/api/webhooks/[^\s\"'<>]+",
    re.IGNORECASE,
)

_URL_USERINFO_RE = re.compile(r"(?i)\b(https?://)[^/\s:@]+:[^@\s]+@")

_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:access_token|token|secret|key|signature|sig|password)=)[^&\s\"'<>]+"
)

_AUTHORIZATION_RE = re.compile(r"(?i)(authorization\s*[:=]\s*)(?:(?:bearer|basic|token)\s+)?\S+")

_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]{8,}")

_KEY_VALUE_RE = re.compile(rf"(?i)\b({_SENSITIVE_TOKEN}\s*[:=]\s*)([^\s,;\"']+)")


def is_sensitive_key(key: str) -> bool:
    """Return True when a key or option name looks like it holds a secret."""

    return bool(_SENSITIVE_KEY_RE.search(key))


def _option_key(token: str) -> str:
    """Normalize an option token such as ``--api-key`` for sensitivity checks."""

    stripped = token.lstrip("-")
    return stripped.split("=", 1)[0]


def redact_text(text: str, *, extra_secrets: Iterable[str] = ()) -> str:
    """Redact common credential patterns and explicitly known secret values."""

    if not text:
        return text

    def _mask_webhook(match: re.Match[str]) -> str:
        if _DISCORD_WEBHOOK_URL_RE.fullmatch(match.group(0)):
            return "https://discord.com/api/webhooks/***"
        return "https://webhook/***"

    redacted = _ANY_WEBHOOK_URL_RE.sub(_mask_webhook, text)
    redacted = _URL_USERINFO_RE.sub(rf"\1{REDACTED}:{REDACTED}@", redacted)
    redacted = _QUERY_SECRET_RE.sub(rf"\1{REDACTED}", redacted)
    redacted = _AUTHORIZATION_RE.sub(rf"\1{REDACTED}", redacted)
    redacted = _BEARER_RE.sub(rf"\1{REDACTED}", redacted)
    redacted = _KEY_VALUE_RE.sub(rf"\1{REDACTED}", redacted)
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            redacted = redacted.replace(secret, REDACTED)
    return redacted


def redact_args(args: Sequence[str]) -> list[str]:
    """Return a copy of an argument list with secrets masked."""

    redacted: list[str] = []
    i = 0
    while i < len(args):
        token = str(args[i])
        if token.startswith("-"):
            if "=" in token:
                name, value = token.split("=", 1)
                if is_sensitive_key(_option_key(name)):
                    redacted.append(f"{name}={REDACTED}")
                else:
                    redacted.append(f"{name}={redact_text(value)}")
                i += 1
                continue
            if is_sensitive_key(_option_key(token)):
                redacted.append(token)
                if i + 1 < len(args) and not str(args[i + 1]).startswith("-"):
                    redacted.append(REDACTED)
                    i += 2
                    continue
                i += 1
                continue
            redacted.append(redact_text(token))
            i += 1
            continue
        if "=" in token:
            key, value = token.split("=", 1)
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) and is_sensitive_key(key):
                redacted.append(f"{key}={REDACTED}")
            else:
                redacted.append(redact_text(token))
            i += 1
            continue
        redacted.append(redact_text(token))
        i += 1
    return redacted


def sensitive_argument_values(args: Sequence[str]) -> list[str]:
    """Collect values that follow sensitive options or assignments."""

    values: list[str] = []
    i = 0
    while i < len(args):
        token = str(args[i])
        if token.startswith("-") and "=" in token:
            name, value = token.split("=", 1)
            if is_sensitive_key(_option_key(name)) and value:
                values.append(value)
            i += 1
            continue
        if (
            token.startswith("-")
            and is_sensitive_key(_option_key(token))
            and i + 1 < len(args)
            and not str(args[i + 1]).startswith("-")
        ):
            values.append(str(args[i + 1]))
            i += 2
            continue
        if "=" in token and not token.startswith("-"):
            key, value = token.split("=", 1)
            if is_sensitive_key(key) and value:
                values.append(value)
        i += 1
    return values


def redact_mapping(data: Mapping[str, Any], *, key: str | None = None) -> Any:
    """Recursively redact sensitive mapping keys and embedded secrets."""

    if key is not None and is_sensitive_key(key):
        return REDACTED
    result: dict[str, Any] = {}
    for item_key, value in data.items():
        key_text = str(item_key)
        if is_sensitive_key(key_text):
            result[key_text] = REDACTED
        elif isinstance(value, Mapping):
            result[key_text] = redact_mapping(value, key=key_text)
        elif isinstance(value, (list, tuple)):
            result[key_text] = [
                redact_mapping(item, key=key_text)
                if isinstance(item, Mapping)
                else _redact_value(item)
                for item in value
            ]
        elif isinstance(value, str):
            result[key_text] = redact_text(value)
        else:
            result[key_text] = value
    return result


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return redact_mapping(value)
    return value


def format_command(command: Sequence[str]) -> str:
    """Format a command for display with sensitive arguments redacted."""

    return shlex.join(redact_args(command))
