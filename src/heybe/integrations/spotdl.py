"""spotDL adapter for playlist folders and library synchronization."""

from __future__ import annotations

from pathlib import Path

from heybe.core.errors import ExternalCommandError
from heybe.integrations.base import BinaryToolAdapter

SPOTDL_INSTALL_HINT = "Install spotDL separately, for example with `uv tool install spotdl`."
SPOTDL_OUTPUT_TEMPLATE = "{artists} - {title}.{output-ext}"


class SpotDLAdapter(BinaryToolAdapter):
    """Inspect and synchronize playlists with a locally installed spotDL binary."""

    name = "spotdl"
    description = "spotDL music downloader and music library synchronizer."
    install_hint = SPOTDL_INSTALL_HINT
    version_args = ("--version",)

    def sync_command(
        self,
        query: str | Path,
        *,
        executable: str,
        save_file: Path | None = None,
        cookie_file: Path | None = None,
    ) -> list[str]:
        """Build a shell-free spotDL sync command for a query or sync file."""

        command = [
            executable,
            "sync",
            str(query),
            "--output",
            SPOTDL_OUTPUT_TEMPLATE,
            "--audio",
            "youtube-music",
        ]
        if save_file is not None:
            command.extend(["--save-file", str(save_file)])
        if cookie_file is not None:
            command.extend(["--cookie-file", str(cookie_file)])
        return command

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
