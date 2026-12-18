"""spotDL adapter limited to local discovery and inspection."""

from __future__ import annotations

from heybe.core.errors import ExternalCommandError
from heybe.integrations.base import BinaryToolAdapter

SPOTDL_INSTALL_HINT = "Install spotDL separately, for example with `uv tool install spotdl`."


class SpotDLAdapter(BinaryToolAdapter):
    """Inspect a locally installed spotDL binary without downloading music."""

    name = "spotdl"
    description = "spotDL music downloader (local inspection only)."
    install_hint = SPOTDL_INSTALL_HINT
    version_args = ("--version",)

    def help_text(self) -> str:
        executable = self.require()
        result = self.runner.run(
            [executable, "--help"],
            timeout=self.timeout,
            check=True,
        )
        text = (result.stdout or result.stderr).strip()
        if not text:
            raise ExternalCommandError(
                "spotdl --help produced no output.",
                returncode=result.returncode,
            )
        return text
