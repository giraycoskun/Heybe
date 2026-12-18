"""Lightweight registry for built-in command groups."""

from __future__ import annotations

import importlib
from dataclasses import dataclass

import typer


@dataclass(frozen=True)
class ModuleSpec:
    name: str
    summary: str
    module: str

    def load_app(self) -> typer.Typer:
        module = importlib.import_module(self.module)
        factory = module.create_app
        return factory()


MODULES: tuple[ModuleSpec, ...] = (
    ModuleSpec(
        name="dev",
        summary="Generate secrets, UUIDs, timestamps, and transform JSON or base64.",
        module="heybe.modules.dev",
    ),
    ModuleSpec(
        name="media",
        summary="Inspect, convert, compress, and extract assets from local media.",
        module="heybe.modules.media",
    ),
    ModuleSpec(
        name="music",
        summary="Create spotDL playlist folders and synchronize your music library.",
        module="heybe.modules.music",
    ),
    ModuleSpec(
        name="files",
        summary="Find large files and duplicates, and compute streaming checksums.",
        module="heybe.modules.files",
    ),
    ModuleSpec(
        name="system",
        summary="Inspect disk, memory, and overall system information.",
        module="heybe.modules.system",
    ),
    ModuleSpec(
        name="notify",
        summary="Send notifications through configured providers such as Discord.",
        module="heybe.modules.notify",
    ),
    ModuleSpec(
        name="scripts",
        summary="Register and run your own local scripts.",
        module="heybe.modules.scripts",
    ),
    ModuleSpec(
        name="jobs",
        summary="Manage scheduled jobs, native timers, logs, and execution history.",
        module="heybe.modules.jobs",
    ),
    ModuleSpec(
        name="tools",
        summary="Discover optional external tools and inspect their versions.",
        module="heybe.modules.tools",
    ),
    ModuleSpec(
        name="config",
        summary="Configure, inspect, validate, initialize, and edit Heybe settings.",
        module="heybe.modules.config",
    ),
)


def module_specs() -> tuple[ModuleSpec, ...]:
    return MODULES
