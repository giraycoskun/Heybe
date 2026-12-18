"""Business logic for system inspection utilities."""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Any

from heybe import __version__
from heybe.core.errors import NotFoundError


def _lazy_psutil() -> Any:
    import psutil

    return psutil


def disk_usage_entries(path: str | None = None) -> list[dict[str, Any]]:
    """Return disk usage entries for all mounted filesystems or one path."""

    psutil = _lazy_psutil()
    if path is not None:
        target = Path(path).expanduser()
        if not target.exists():
            raise NotFoundError(f"Path does not exist: {target}")
        usage = psutil.disk_usage(str(target))
        device = ""
        fstype = ""
        try:
            resolved = str(target.resolve())
            best_mount = ""
            for partition in psutil.disk_partitions(all=False):
                mount = str(partition.mountpoint)
                if (resolved == mount or resolved.startswith(mount.rstrip("/") + "/")) and (
                    len(mount) > len(best_mount)
                ):
                    best_mount = mount
                    device = str(partition.device)
                    fstype = str(partition.fstype)
        except OSError:
            pass
        return [
            {
                "device": device,
                "mountpoint": str(target),
                "fstype": fstype,
                "total_bytes": int(usage.total),
                "used_bytes": int(usage.used),
                "free_bytes": int(usage.free),
                "percent": round(float(usage.percent), 1),
            }
        ]

    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        partitions = psutil.disk_partitions(all=False)
    except (OSError, PermissionError):
        partitions = []
    for partition in partitions:
        mountpoint = str(partition.mountpoint)
        if mountpoint in seen:
            continue
        try:
            usage = psutil.disk_usage(mountpoint)
        except (OSError, PermissionError):
            continue
        seen.add(mountpoint)
        entries.append(
            {
                "device": str(partition.device),
                "mountpoint": mountpoint,
                "fstype": str(partition.fstype),
                "total_bytes": int(usage.total),
                "used_bytes": int(usage.used),
                "free_bytes": int(usage.free),
                "percent": round(float(usage.percent), 1),
            }
        )
    if not entries:
        fallback = Path.home().anchor or "/"
        usage = psutil.disk_usage(fallback)
        entries.append(
            {
                "device": "",
                "mountpoint": fallback,
                "fstype": "",
                "total_bytes": int(usage.total),
                "used_bytes": int(usage.used),
                "free_bytes": int(usage.free),
                "percent": round(float(usage.percent), 1),
            }
        )
    return entries


def memory_info() -> dict[str, Any]:
    """Return memory and swap usage statistics."""

    psutil = _lazy_psutil()
    memory = psutil.virtual_memory()
    swap = psutil.swap_memory()
    return {
        "memory": {
            "total_bytes": int(memory.total),
            "available_bytes": int(memory.available),
            "used_bytes": int(memory.used),
            "free_bytes": int(memory.free),
            "percent": round(float(memory.percent), 1),
        },
        "swap": {
            "total_bytes": int(swap.total),
            "used_bytes": int(swap.used),
            "free_bytes": int(swap.free),
            "percent": round(float(swap.percent), 1),
        },
    }


def _safe_call(default: Any, function: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return function(*args, **kwargs)
    except Exception:
        return default


def system_report() -> dict[str, Any]:
    """Collect a structured overview of the current machine and Python runtime."""

    psutil = _lazy_psutil()
    boot_time = _safe_call(None, psutil.boot_time)
    uptime_seconds: float | None = None
    if boot_time is not None:
        import time

        uptime_seconds = round(max(0.0, time.time() - float(boot_time)), 1)

    load_average: list[float] | None = None
    if hasattr(os, "getloadavg"):
        try:
            load_average = [round(value, 2) for value in os.getloadavg()]
        except OSError:
            load_average = None

    memory: dict[str, Any]
    try:
        memory = memory_info()["memory"]
    except Exception:
        memory = {}

    disk: dict[str, Any] = {}
    try:
        usage = psutil.disk_usage(str(Path.home().anchor or Path("/")))
        disk = {
            "mountpoint": str(Path.home().anchor or Path("/")),
            "total_bytes": int(usage.total),
            "used_bytes": int(usage.used),
            "free_bytes": int(usage.free),
            "percent": round(float(usage.percent), 1),
        }
    except Exception:
        disk = {}

    return {
        "hostname": platform.node(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
        },
        "python": {
            "version": platform.python_version(),
            "executable": sys.executable,
        },
        "heybe": {"version": __version__},
        "cpu": {
            "logical_cores": _safe_call(os.cpu_count(), psutil.cpu_count, logical=True),
            "physical_cores": _safe_call(None, psutil.cpu_count, logical=False),
            "load_average": load_average,
        },
        "memory": memory,
        "disk": disk,
        "uptime_seconds": uptime_seconds,
    }
