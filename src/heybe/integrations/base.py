"""Shared types and base helpers for external tool adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from heybe.core.errors import HeybeError
from heybe.core.process import ProcessResult, ProcessRunner

DEFAULT_TOOL_TIMEOUT = 15.0


@dataclass(frozen=True)
class ToolInspection:
    name: str
    description: str
    available: bool
    executable: str | None
    version: str | None
    install_hint: str
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "available": self.available,
            "executable": self.executable,
            "version": self.version,
            "install_hint": self.install_hint,
            "error": self.error,
        }


class BinaryToolAdapter:
    """Base adapter for optional command-line binaries."""

    name: str
    description: str
    install_hint: str
    version_args: tuple[str, ...] = ("--version",)

    def __init__(
        self,
        *,
        runner: ProcessRunner,
        path_override: str | None = None,
        timeout: float = DEFAULT_TOOL_TIMEOUT,
    ) -> None:
        self.runner = runner
        self.path_override = path_override
        self.timeout = timeout

    def find(self) -> str | None:
        return self.runner.find(self.name, override=self.path_override)

    def require(self) -> str:
        return self.runner.resolve(
            self.name,
            override=self.path_override,
            hint=self.install_hint,
        )

    def _extract_version(self, result: ProcessResult) -> str:
        combined = result.stdout.strip() or result.stderr.strip()
        for line in combined.splitlines():
            stripped = line.strip()
            if stripped:
                return stripped
        return "unknown"

    def version(self) -> str:
        executable = self.require()
        result = self.runner.run(
            [executable, *self.version_args],
            timeout=self.timeout,
            check=True,
        )
        return self._extract_version(result)

    def inspect(self) -> ToolInspection:
        executable = self.find()
        if executable is None:
            return ToolInspection(
                name=self.name,
                description=self.description,
                available=False,
                executable=None,
                version=None,
                install_hint=self.install_hint,
                error="not found on PATH",
            )
        try:
            version = self.version()
        except HeybeError as exc:
            return ToolInspection(
                name=self.name,
                description=self.description,
                available=True,
                executable=executable,
                version=None,
                install_hint=self.install_hint,
                error=exc.message,
            )
        return ToolInspection(
            name=self.name,
            description=self.description,
            available=True,
            executable=executable,
            version=version,
            install_hint=self.install_hint,
        )
