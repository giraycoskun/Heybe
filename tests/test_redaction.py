"""Tests for credential and sensitive-argument redaction."""

from __future__ import annotations

from heybe.core.redaction import (
    REDACTED,
    format_command,
    is_sensitive_key,
    redact_args,
    redact_mapping,
    redact_text,
    sensitive_argument_values,
)


def test_is_sensitive_key():
    for key in (
        "password",
        "HEYBE_DISCORD_WEBHOOK_URL",
        "api_key",
        "API-KEY",
        "GITHUB_TOKEN",
        "Authorization",
        "--token",
        "private_key",
        "cookie",
    ):
        assert is_sensitive_key(key), key
    for key in ("author", "message", "path", "concurrency", "tokenless"):
        assert not is_sensitive_key(key), key
    assert is_sensitive_key("notify.ntfy_topic")
    assert is_sensitive_key("HEYBE_NOTIFY_NTFY_TOPIC")


def test_redact_args_masks_sensitive_options_and_assignments():
    args = [
        "tool",
        "--token",
        "abc123",
        "--password=hunter2",
        "--normal",
        "visible",
        "API_TOKEN=topsecret",
        "MODE=fast",
        "--api-key",
        "--next-flag",
    ]
    redacted = redact_args(args)
    assert redacted == [
        "tool",
        "--token",
        REDACTED,
        f"--password={REDACTED}",
        "--normal",
        "visible",
        f"API_TOKEN={REDACTED}",
        "MODE=fast",
        "--api-key",
        "--next-flag",
    ]
    assert "abc123" not in format_command(args)
    assert "hunter2" not in format_command(args)
    assert "topsecret" not in format_command(args)


def test_sensitive_argument_values_collects_values():
    args = [
        "--token",
        "abc",
        "--password=def",
        "API_TOKEN=ghi",
        "--normal",
        "ok",
        "AUTH_TOKEN=jkl",
    ]
    assert sensitive_argument_values(args) == ["abc", "def", "ghi", "jkl"]


def test_redact_text_masks_common_credential_patterns():
    webhook = "https://discord.com/api/webhooks/123456/very-secret-token"
    text = (
        f"posting to {webhook}\n"
        "Authorization: Bearer abcdefghijklmnop\n"
        "https://user:pass@example.com/path?token=secret123&x=1\n"
        "api_key=mykey123 password: hunter2\n"
        "extra super-secret-value here"
    )
    redacted = redact_text(text, extra_secrets=["super-secret-value"])
    assert webhook not in redacted
    assert "https://discord.com/api/webhooks/***" in redacted
    assert "abcdefghijklmnop" not in redacted
    assert "user:pass" not in redacted
    assert "secret123" not in redacted
    assert "mykey123" not in redacted
    assert "hunter2" not in redacted
    assert "super-secret-value" not in redacted
    assert "https://example.com/webhook/abc123" not in redact_text(
        "see https://example.com/webhook/abc123 for details"
    )
    assert "***" in redacted
    assert redact_text("") == ""


def test_redact_mapping_recursively_redacts_sensitive_keys():
    data = {
        "url": "https://discord.com/api/webhooks/1/token",
        "env": {"API_TOKEN": "secret-token", "MODE": "fast"},
        "password": "plain",
        "nested": [{"token": "abc", "label": "ok"}],
    }
    redacted = redact_mapping(data)
    assert redacted["password"] == REDACTED
    assert redacted["env"]["API_TOKEN"] == REDACTED
    assert redacted["env"]["MODE"] == "fast"
    assert redacted["nested"][0]["token"] == REDACTED
    assert redacted["nested"][0]["label"] == "ok"
    assert "token" not in redacted["url"].split("/")[-1]
