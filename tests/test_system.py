"""Tests for system utilities and formatting helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heybe.core.errors import NotFoundError
from heybe.modules.system import service as system_service
from heybe.ui.format import format_bytes, format_duration, format_utc_display
from tests.helpers import parse_json


def _fake_psutil(monkeypatch):
    partitions = [
        SimpleNamespace(device="/dev/sda1", mountpoint="/", fstype="ext4"),
        SimpleNamespace(device="/dev/sda1", mountpoint="/", fstype="ext4"),
        SimpleNamespace(device="/dev/sdb1", mountpoint="/mnt/data", fstype="xfs"),
    ]

    def disk_partitions(all=False):
        return partitions

    def disk_usage(path):
        if path == "/mnt/data":
            return SimpleNamespace(total=2000, used=1500, free=500, percent=75.0)
        return SimpleNamespace(total=1000, used=400, free=600, percent=40.0)

    def virtual_memory():
        return SimpleNamespace(total=16_000, available=10_000, used=6_000, free=2_000, percent=37.5)

    def swap_memory():
        return SimpleNamespace(total=4_000, used=1_000, free=3_000, percent=25.0)

    monkeypatch.setattr("psutil.disk_partitions", disk_partitions)
    monkeypatch.setattr("psutil.disk_usage", disk_usage)
    monkeypatch.setattr("psutil.virtual_memory", virtual_memory)
    monkeypatch.setattr("psutil.swap_memory", swap_memory)
    monkeypatch.setattr("psutil.cpu_count", lambda logical=True: 8 if logical else 4)
    monkeypatch.setattr("psutil.boot_time", lambda: 1000.0)


def test_disk_usage_entries(monkeypatch, tmp_path):
    _fake_psutil(monkeypatch)
    entries = system_service.disk_usage_entries()
    assert [entry["mountpoint"] for entry in entries] == ["/", "/mnt/data"]
    assert entries[0]["total_bytes"] == 1000
    assert entries[1]["percent"] == 75.0

    one = system_service.disk_usage_entries(str(tmp_path))
    assert len(one) == 1
    assert one[0]["mountpoint"] == str(tmp_path)

    with pytest.raises(NotFoundError):
        system_service.disk_usage_entries("/no/such/path")


def test_disk_usage_entries_fallback(monkeypatch):
    _fake_psutil(monkeypatch)
    monkeypatch.setattr("psutil.disk_partitions", lambda all=False: [])
    entries = system_service.disk_usage_entries()
    assert len(entries) == 1
    assert entries[0]["total_bytes"] == 1000


def test_disk_usage_entries_fallback_when_partitions_fail(monkeypatch):
    _fake_psutil(monkeypatch)

    def boom(all=False):
        raise PermissionError("denied")

    monkeypatch.setattr("psutil.disk_partitions", boom)
    entries = system_service.disk_usage_entries()
    assert len(entries) == 1


def test_memory_info(monkeypatch):
    _fake_psutil(monkeypatch)
    data = system_service.memory_info()
    assert data["memory"]["total_bytes"] == 16_000
    assert data["memory"]["percent"] == 37.5
    assert data["swap"]["used_bytes"] == 1_000
    assert data["swap"]["percent"] == 25.0


def test_system_report(monkeypatch):
    _fake_psutil(monkeypatch)
    monkeypatch.setattr("platform.node", lambda: "test-host")
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr("platform.release", lambda: "6.0.0")
    monkeypatch.setattr("platform.version", lambda: "#1")
    monkeypatch.setattr("platform.machine", lambda: "x86_64")
    monkeypatch.setattr("platform.python_version", lambda: "3.13.0")
    monkeypatch.setattr("time.time", lambda: 4600.0)
    report = system_service.system_report()
    assert report["hostname"] == "test-host"
    assert report["platform"]["system"] == "Linux"
    assert report["memory"]["total_bytes"] == 16_000
    assert report["disk"]["total_bytes"] == 1000
    assert report["cpu"]["logical_cores"] == 8
    assert report["cpu"]["physical_cores"] == 4
    assert report["uptime_seconds"] == 3600.0
    assert report["heybe"]["version"]


def test_system_cli_json_and_human(invoke, monkeypatch):
    _fake_psutil(monkeypatch)
    disk_json = invoke(["system", "disk", "--json"])
    assert disk_json.exit_code == 0
    assert len(parse_json(disk_json)["partitions"]) == 2

    memory_json = invoke(["system", "memory", "--json"])
    assert memory_json.exit_code == 0
    assert parse_json(memory_json)["memory"]["total_bytes"] == 16_000

    disk_human = invoke(["system", "disk"])
    assert disk_human.exit_code == 0
    assert "Disk usage" in disk_human.stdout

    memory_human = invoke(["system", "memory"])
    assert "Memory" in memory_human.stdout
    assert "Swap" in memory_human.stdout

    report_json = invoke(["system", "report", "--json"])
    assert report_json.exit_code == 0
    assert "platform" in parse_json(report_json)
    report_human = invoke(["system", "report"])
    assert report_human.exit_code == 0

    missing = invoke(["system", "disk", "/definitely/missing/path"])
    assert missing.exit_code == 1


def test_format_helpers():
    assert format_bytes(0) == "0 B"
    assert format_bytes(1024) == "1.0 KiB"
    assert format_bytes(1024 * 1024 * 3) == "3.0 MiB"
    assert format_bytes(1024**3) == "1.0 GiB"
    assert format_duration(0.123) == "0.12s"
    assert format_duration(65) == "1m 5s"
    assert format_duration(3725) == "1h 2m"
    assert format_duration(-1) == "0.00s"
    assert format_utc_display(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)) == "2026-01-02 03:04:05"
    assert format_utc_display("2026-01-02T03:04:05.000000Z") == "2026-01-02 03:04:05"
