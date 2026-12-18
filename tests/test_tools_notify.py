"""Tests for external tool adapters and Discord notifications."""

from __future__ import annotations

import json
import threading
import time

import httpx
import pytest

from heybe.core.errors import ConfigurationError, NotificationError, UsageError
from heybe.integrations.base import ToolInspection
from heybe.integrations.discord import (
    DiscordProvider,
    resolve_webhook_url,
    validate_message,
    validate_webhook_url,
)
from heybe.integrations.notifications import DeliveryResult
from heybe.modules.notify import service as notify_service
from heybe.modules.tools import service as tools_service
from tests.helpers import parse_json

WEBHOOK = "https://discord.com/api/webhooks/123456/test-token"


def test_tools_with_fake_binaries(invoke, make_executable):
    ffmpeg = make_executable(
        "ffmpeg",
        'if [ "$1" = "-version" ]; then echo "ffmpeg version 9.9"; exit 0; fi\nexit 1\n',
    )
    ffprobe = make_executable(
        "ffprobe",
        'if [ "$1" = "-version" ]; then echo "ffprobe version 9.9"; exit 0; fi\nexit 1\n',
    )
    spotdl = make_executable(
        "spotdl",
        'if [ "$1" = "--version" ]; then echo "spotdl 4.2.0"; exit 0; fi\n'
        'if [ "$1" = "--help" ]; then echo "usage: spotdl [options]"; exit 0; fi\n'
        "exit 1\n",
    )
    env = {
        "HEYBE_TOOLS_FFMPEG": str(ffmpeg),
        "HEYBE_TOOLS_FFPROBE": str(ffprobe),
        "HEYBE_TOOLS_SPOTDL": str(spotdl),
    }
    listing = invoke(["tools", "list", "--json"], env=env)
    assert listing.exit_code == 0
    payload = parse_json(listing)
    assert {tool["name"]: tool["available"] for tool in payload["tools"]} == {
        "ffmpeg": True,
        "ffprobe": True,
        "spotdl": True,
    }
    human_list = invoke(["tools", "list"], env=env)
    assert "Supported tools" in human_list.stdout

    doctor = invoke(["tools", "doctor", "--json"], env=env)
    assert doctor.exit_code == 0
    doctor_payload = parse_json(doctor)
    assert doctor_payload["all_available"] is True
    versions = {tool["name"]: tool["version"] for tool in doctor_payload["tools"]}
    assert versions == {
        "ffmpeg": "ffmpeg version 9.9",
        "ffprobe": "ffprobe version 9.9",
        "spotdl": "spotdl 4.2.0",
    }
    human_doctor = invoke(["tools", "doctor"], env=env)
    assert "Tool doctor" in human_doctor.stdout

    ffmpeg_version = invoke(["tools", "ffmpeg", "version"], env=env)
    assert ffmpeg_version.exit_code == 0
    assert ffmpeg_version.stdout.strip() == "ffmpeg version 9.9"

    ffprobe_version = invoke(["tools", "ffprobe", "version", "--json"], env=env)
    assert parse_json(ffprobe_version)["version"] == "ffprobe version 9.9"

    spotdl_version = invoke(["tools", "spotdl", "version", "--json"], env=env)
    assert spotdl_version.exit_code == 0
    assert parse_json(spotdl_version)["version"] == "spotdl 4.2.0"

    spotdl_help = invoke(["tools", "spotdl", "help"], env=env)
    assert spotdl_help.exit_code == 0
    assert "usage: spotdl" in spotdl_help.stdout

    spotdl_help_json = invoke(["tools", "spotdl", "help", "--json"], env=env)
    assert "usage: spotdl" in parse_json(spotdl_help_json)["help"]

    bad_sub = invoke(["tools", "spotdl", "bogus"], env=env)
    assert bad_sub.exit_code == 2


def test_tools_doctor_inspects_adapters_concurrently(monkeypatch):
    active = 0
    peak = 0
    lock = threading.Lock()

    class FakeAdapter:
        def __init__(self, name: str) -> None:
            self.name = name

        def inspect(self):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                time.sleep(0.05)
            finally:
                with lock:
                    active -= 1
            return ToolInspection(
                name=self.name,
                description=f"{self.name} tool",
                available=True,
                executable=self.name,
                version="1.0",
                install_hint="install",
            )

    def fake_build_adapters(config, runner):
        return {name: FakeAdapter(name) for name in tools_service.TOOL_NAMES}

    monkeypatch.setattr(tools_service, "build_adapters", fake_build_adapters)
    inspections = tools_service.doctor_tools(object(), object())
    assert peak >= 2
    assert [inspection.name for inspection in inspections] == list(tools_service.TOOL_NAMES)


def test_tools_missing_binaries(invoke):
    env = {
        "HEYBE_TOOLS_FFMPEG": "/no/such/ffmpeg",
        "HEYBE_TOOLS_FFPROBE": "/no/such/ffprobe",
        "HEYBE_TOOLS_SPOTDL": "/no/such/spotdl",
    }
    listing = invoke(["tools", "list", "--json"], env=env)
    assert listing.exit_code == 0
    assert all(not tool["available"] for tool in parse_json(listing)["tools"])

    doctor = invoke(["tools", "doctor", "--json"], env=env)
    assert doctor.exit_code == 0
    payload = parse_json(doctor)
    assert payload["all_available"] is False
    assert all(tool["error"] == "not found on PATH" for tool in payload["tools"])

    missing = invoke(["tools", "ffmpeg", "version"], env=env)
    assert missing.exit_code == 3
    assert "not found" in missing.stderr
    assert "Hint:" in missing.stderr

    missing_spotdl = invoke(["tools", "spotdl", "version"], env=env)
    assert missing_spotdl.exit_code == 3
    assert "spotDL" in missing_spotdl.stderr or "spotdl" in missing_spotdl.stderr


def test_tools_config_file_and_env_precedence(invoke, make_executable, tmp_path):
    from_config = make_executable("spotdl-config", 'echo "config 1.0"\n')
    from_env = make_executable("spotdl-env", 'echo "env 2.0"\n')
    config = tmp_path / "config.toml"
    config.write_text(f"[tools]\nspotdl = {json.dumps(str(from_config))}\n", encoding="utf-8")
    args = ["tools", "doctor", "--json", "--config", str(config)]

    configured = invoke(args, env={"HEYBE_TOOLS_SPOTDL": None})
    spotdl = {tool["name"]: tool for tool in parse_json(configured)["tools"]}["spotdl"]
    assert spotdl["available"] is True
    assert spotdl["executable"] == str(from_config)
    assert spotdl["version"] == "config 1.0"

    overridden = invoke(args, env={"HEYBE_TOOLS_SPOTDL": str(from_env)})
    spotdl2 = {tool["name"]: tool for tool in parse_json(overridden)["tools"]}["spotdl"]
    assert spotdl2["executable"] == str(from_env)
    assert spotdl2["version"] == "env 2.0"


def test_discord_provider_success_and_request_shape():
    requests: list[httpx.Request] = []
    timeouts: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(204)

    def factory(timeout: float) -> httpx.Client:
        timeouts.append(timeout)
        return httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout)

    provider = DiscordProvider(WEBHOOK, timeout=7.5, client_factory=factory)
    result = provider.send("hello world")
    assert result == DeliveryResult(provider="discord", success=True, status_code=204)
    assert timeouts == [7.5]
    assert len(requests) == 1
    assert requests[0].method == "POST"
    assert str(requests[0].url) == WEBHOOK
    assert json.loads(requests[0].content) == {"content": "hello world"}
    assert provider.name == "discord"


def test_discord_provider_200_success():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "1"})

    provider = DiscordProvider(
        WEBHOOK,
        client_factory=lambda timeout: httpx.Client(
            transport=httpx.MockTransport(handler), timeout=timeout
        ),
    )
    assert provider.send("ok").status_code == 200


def test_discord_provider_http_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="bad request token=supersecret")

    provider = DiscordProvider(
        WEBHOOK,
        client_factory=lambda timeout: httpx.Client(
            transport=httpx.MockTransport(handler), timeout=timeout
        ),
    )
    with pytest.raises(NotificationError) as exc_info:
        provider.send("message")
    message = str(exc_info.value)
    assert "HTTP 400" in message
    assert "supersecret" not in message
    assert "***" in message


def test_discord_provider_rate_limit():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "5"}, text="slow down")

    provider = DiscordProvider(
        WEBHOOK,
        client_factory=lambda timeout: httpx.Client(
            transport=httpx.MockTransport(handler), timeout=timeout
        ),
    )
    with pytest.raises(NotificationError) as exc_info:
        provider.send("message")
    assert "429" in str(exc_info.value)
    assert "5 seconds" in str(exc_info.value)


def test_discord_provider_timeout_and_network_error():
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider = DiscordProvider(
        WEBHOOK,
        timeout=1.5,
        client_factory=lambda timeout: httpx.Client(
            transport=httpx.MockTransport(timeout_handler), timeout=timeout
        ),
    )
    with pytest.raises(NotificationError) as exc_info:
        provider.send("message")
    assert "timed out" in str(exc_info.value).lower()

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("cannot connect", request=request)

    provider2 = DiscordProvider(
        WEBHOOK,
        client_factory=lambda timeout: httpx.Client(
            transport=httpx.MockTransport(connect_handler), timeout=timeout
        ),
    )
    with pytest.raises(NotificationError) as exc_info2:
        provider2.send("message")
    assert "Could not reach" in str(exc_info2.value)


def test_discord_validation_and_resolution():
    assert validate_webhook_url(f" {WEBHOOK} ") == WEBHOOK
    assert validate_webhook_url("https://example.com/hook") == "https://example.com/hook"
    for bad in ["", "not-a-url", "ftp://example.com/hook", "https://", "https://exa mple.com"]:
        with pytest.raises(ConfigurationError):
            validate_webhook_url(bad)

    assert (
        resolve_webhook_url(
            {
                "HEYBE_DISCORD_WEBHOOK_URL": WEBHOOK,
                "DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/2/y",
            }
        )
        == WEBHOOK
    )
    fallback = "https://discord.com/api/webhooks/3/z"
    assert resolve_webhook_url({"DISCORD_WEBHOOK_URL": fallback}) == fallback
    with pytest.raises(ConfigurationError) as exc_info:
        resolve_webhook_url({})
    assert "HEYBE_DISCORD_WEBHOOK_URL" in (exc_info.value.hint or "")

    assert validate_message("hello") == "hello"
    with pytest.raises(UsageError):
        validate_message("   ")
    with pytest.raises(UsageError):
        validate_message("x" * 2001)


def test_provider_factory_unknown_provider():
    with pytest.raises(UsageError):
        notify_service.build_provider("carrier-pigeon", {}, timeout=1.0)


def test_notify_providers_command_does_not_leak_url(invoke):
    payload = invoke(["notify", "providers", "--json"], env={"DISCORD_WEBHOOK_URL": WEBHOOK})
    assert payload.exit_code == 0
    assert WEBHOOK not in payload.stdout
    assert parse_json(payload)["providers"][0]["configured"] is True
    unconfigured = invoke(["notify", "providers", "--json"])
    assert parse_json(unconfigured)["providers"][0]["configured"] is False


def test_notify_discord_dry_run(invoke):
    result = invoke(["notify", "discord", "hello there", "--dry-run"])
    assert result.exit_code == 0
    assert "Would send Discord notification: hello there" in result.stdout

    json_result = invoke(["notify", "discord", "hello", "--dry-run", "--json"])
    payload = parse_json(json_result)
    assert payload["dry_run"] is True
    assert payload["delivered"] is False
    assert payload["message"] == "hello"

    assert invoke(["notify", "discord", "", "--dry-run"]).exit_code == 2
    assert invoke(["notify", "discord", "x" * 2001, "--dry-run"]).exit_code == 2


def test_notify_discord_missing_webhook_errors(invoke):
    result = invoke(["notify", "discord", "hello"])
    assert result.exit_code == 2
    assert "not configured" in result.stderr


def test_notify_discord_cli_with_injected_provider(invoke, monkeypatch, tmp_path):
    import heybe.modules.notify.cli as notify_cli

    calls: list[dict] = []

    class StubProvider:
        name = "discord"

        def send(self, message: str) -> DeliveryResult:
            return DeliveryResult(provider="discord", success=True, status_code=204)

    def fake_build(name, env, *, timeout=10.0, client_factory=None):
        calls.append(
            {"name": name, "timeout": timeout, "has_webhook": "HEYBE_DISCORD_WEBHOOK_URL" in env}
        )
        return StubProvider()

    monkeypatch.setattr(notify_cli, "build_provider", fake_build)
    config = tmp_path / "config.toml"
    config.write_text("[notify]\ndiscord_timeout = 3.5\n", encoding="utf-8")

    human = invoke(
        ["notify", "discord", "hello", "--config", str(config)],
        env={"HEYBE_DISCORD_WEBHOOK_URL": WEBHOOK},
    )
    assert human.exit_code == 0
    assert "Discord notification sent" in human.stdout
    assert calls[-1]["timeout"] == 3.5

    json_result = invoke(
        ["notify", "discord", "hello", "--json", "--config", str(config)],
        env={"HEYBE_DISCORD_WEBHOOK_URL": WEBHOOK},
    )
    assert json_result.exit_code == 0
    assert parse_json(json_result)["delivered"] is True

    class FailingProvider:
        name = "discord"

        def send(self, message: str) -> DeliveryResult:
            raise NotificationError("boom")

    monkeypatch.setattr(notify_cli, "build_provider", lambda *args, **kwargs: FailingProvider())
    failed = invoke(["notify", "discord", "hello"], env={"DISCORD_WEBHOOK_URL": WEBHOOK})
    assert failed.exit_code == 1
    assert "boom" in failed.stderr
