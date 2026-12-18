"""Tests for developer utility commands."""

from __future__ import annotations

import base64
import json
import re
from datetime import UTC, datetime

from heybe.modules.dev.service import (
    decode_base64,
    encode_base64,
    format_json,
    generate_secret,
    generate_uuids,
    timestamp_payload,
)
from tests.helpers import parse_json


def test_generate_secret_outputs_hex_and_validation(invoke, app_paths):
    result = invoke(["dev", "secret", "--bytes", "16"])
    assert result.exit_code == 0
    secret = result.stdout.strip()
    assert len(secret) == 32
    assert re.fullmatch(r"[0-9a-f]+", secret)
    assert not app_paths.history_db.exists()
    assert not app_paths.logs_dir.exists()

    json_result = invoke(["dev", "secret", "--bytes", "8", "--json"])
    payload = parse_json(json_result)
    assert payload["bytes"] == 8
    assert len(payload["secret"]) == 16
    assert payload["encoding"] == "hex"

    invalid = invoke(["dev", "secret", "--bytes", "0"])
    assert invalid.exit_code == 2


def test_secret_generation_uses_secrets_module():
    assert len(generate_secret(32)) == 64
    assert generate_secret(4) != generate_secret(4)


def test_uuid_command(invoke):
    result = invoke(["dev", "uuid", "--count", "3", "--json"])
    payload = parse_json(result)
    assert len(payload["uuids"]) == 3
    for value in payload["uuids"]:
        assert len(value) == 36

    human = invoke(["dev", "uuid"])
    assert re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
        human.stdout.strip(),
    )
    assert invoke(["dev", "uuid", "--count", "0"]).exit_code == 2


def test_generate_uuids_validation():
    assert len(generate_uuids(2)) == 2


def test_timestamp_payload_and_command(invoke):
    fixed = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    payload = timestamp_payload(fixed)
    assert payload["unix"] == 1767323045
    assert payload["iso"] == "2026-01-02T03:04:05.000000Z"
    assert payload["milliseconds"] == 1767323045000
    assert payload["local"]

    cli_json = invoke(["dev", "timestamp", "--json"])
    assert cli_json.exit_code == 0
    data = parse_json(cli_json)
    assert isinstance(data["unix"], int)
    assert data["iso"].endswith("Z")

    cli_human = invoke(["dev", "timestamp"])
    assert "ISO 8601:" in cli_human.stdout
    assert "Unix:" in cli_human.stdout


def test_json_format_business_and_cli(invoke, tmp_path):
    formatted = format_json('{"b": 1, "a": [2]}', indent=2, sort_keys=True)
    assert formatted == '{\n  "a": [\n    2\n  ],\n  "b": 1\n}'

    source = tmp_path / "data.json"
    source.write_text('{"z": 1, "a": {"b": 2}}', encoding="utf-8")
    result = invoke(["dev", "json", "format", str(source), "--sort-keys", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.stdout) == {"a": {"b": 2}, "z": 1}
    assert '"a"' in result.stdout and result.stdout.index('"a"') < result.stdout.index('"z"')

    stdin_result = invoke(
        ["dev", "json", "format", "--indent", "0"],
        input='{"hello": "world"}',
    )
    assert stdin_result.exit_code == 0
    assert stdin_result.stdout.strip() == '{"hello": "world"}'

    invalid = invoke(["dev", "json", "format", str(source)], input="")  # file wins
    assert invalid.exit_code == 0
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    bad_result = invoke(["dev", "json", "format", str(bad)])
    assert bad_result.exit_code == 2
    assert "Invalid JSON" in bad_result.stderr

    nan_file = tmp_path / "nan.json"
    nan_file.write_text('{"x": NaN}', encoding="utf-8")
    assert invoke(["dev", "json", "format", str(nan_file)]).exit_code == 2

    missing = invoke(["dev", "json", "format", str(tmp_path / "missing.json")])
    assert missing.exit_code == 1

    bad_subcommand = invoke(["dev", "json", "unknown"])
    assert bad_subcommand.exit_code == 2


def test_base64_business_and_cli(invoke):
    assert encode_base64("hello world") == base64.b64encode(b"hello world").decode()
    assert decode_base64("aGVsbG8gd29ybGQ=") == "hello world"
    assert decode_base64("aGVs\nbG8=") == "hello"

    encoded = invoke(["dev", "base64", "encode", "hello world"])
    assert encoded.exit_code == 0
    assert encoded.stdout.strip() == "aGVsbG8gd29ybGQ="

    decoded_json = invoke(["dev", "base64", "decode", "aGVsbG8gd29ybGQ=", "--json"])
    assert parse_json(decoded_json) == {"decoded": "hello world"}

    encoded_json = invoke(["dev", "base64", "encode", "hi", "--json"])
    assert parse_json(encoded_json) == {"encoded": "aGk="}

    stdin_encoded = invoke(["dev", "base64", "encode"], input="piped")
    assert stdin_encoded.stdout.strip() == base64.b64encode(b"piped").decode()

    stdin_decoded = invoke(["dev", "base64", "decode", "-"], input="cGlwZWQ=")
    assert stdin_decoded.stdout.strip() == "piped"

    invalid = invoke(["dev", "base64", "decode", "not base64!"])
    assert invalid.exit_code == 2
    assert "Invalid base64" in invalid.stderr

    not_utf8 = invoke(["dev", "base64", "decode", "/w=="])
    assert not_utf8.exit_code == 2
    assert "UTF-8" in not_utf8.stderr

    bad_action = invoke(["dev", "base64", "rot13", "hello"])
    assert bad_action.exit_code == 2
