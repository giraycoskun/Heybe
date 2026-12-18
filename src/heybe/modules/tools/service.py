"""External tool discovery and inspection business logic."""

from __future__ import annotations

from typing import Any

from heybe.core.errors import NotFoundError, UsageError
from heybe.core.process import run_bounded_batch
from heybe.integrations.base import BinaryToolAdapter, ToolInspection
from heybe.integrations.ffmpeg import FFmpegAdapter, FFprobeAdapter
from heybe.integrations.spotdl import SpotDLAdapter

TOOL_NAMES = ("ffmpeg", "ffprobe", "spotdl")
TOOL_INSPECTION_CONCURRENCY = 4


def build_adapters(config: Any, runner: Any) -> dict[str, BinaryToolAdapter]:
    tools = config.tools
    return {
        "ffmpeg": FFmpegAdapter(runner=runner, path_override=tools.ffmpeg),
        "ffprobe": FFprobeAdapter(runner=runner, path_override=tools.ffprobe),
        "spotdl": SpotDLAdapter(runner=runner, path_override=tools.spotdl),
    }


def list_tools(config: Any, runner: Any) -> list[dict[str, Any]]:
    adapters = build_adapters(config, runner)
    entries: list[dict[str, Any]] = []
    for name in TOOL_NAMES:
        adapter = adapters[name]
        executable = adapter.find()
        entries.append(
            {
                "name": adapter.name,
                "description": adapter.description,
                "available": executable is not None,
                "executable": executable,
                "install_hint": adapter.install_hint,
            }
        )
    return entries


def doctor_tools(config: Any, runner: Any) -> list[ToolInspection]:
    adapters = build_adapters(config, runner)
    outcomes = run_bounded_batch(
        list(TOOL_NAMES),
        lambda name: adapters[name].inspect(),
        max_workers=min(len(TOOL_NAMES), TOOL_INSPECTION_CONCURRENCY),
    )
    inspections: list[ToolInspection] = []
    for outcome in outcomes:
        if outcome.error is not None:
            raise outcome.error
        assert outcome.value is not None
        inspections.append(outcome.value)
    return inspections


def _require_adapter(config: Any, runner: Any, name: str) -> BinaryToolAdapter:
    adapters = build_adapters(config, runner)
    if name not in adapters:
        raise UsageError(f"Unknown tool '{name}'.")
    return adapters[name]


def tool_version(name: str, config: Any, runner: Any) -> tuple[str, str]:
    adapter = _require_adapter(config, runner, name)
    version = adapter.version()
    executable = adapter.require()
    return version, executable


def spotdl_help(config: Any, runner: Any) -> tuple[str, str]:
    adapter = _require_adapter(config, runner, "spotdl")
    if not isinstance(adapter, SpotDLAdapter):
        raise NotFoundError("spotDL adapter is unavailable.")
    executable = adapter.require()
    return adapter.help_text(), executable
