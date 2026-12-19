"""Business logic for spotDL playlist folders and music library synchronization."""

from __future__ import annotations

import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from heybe.core.errors import HeybeError, NotFoundError, UsageError
from heybe.core.process import ProcessRunner, run_bounded_batch, validate_concurrency
from heybe.core.redaction import redact_args, redact_text, sensitive_argument_values
from heybe.integrations.spotdl import SpotDLAdapter

MAX_PLAYLIST_NAME_LENGTH = 120


@dataclass(frozen=True)
class SyncTarget:
    """One spotDL sync file and the folder it belongs to."""

    folder: Path
    sync_file: Path

    @property
    def playlist(self) -> str:
        return self.folder.name

    def to_dict(self) -> dict[str, Any]:
        return {
            "playlist": self.playlist,
            "folder": str(self.folder),
            "sync_file": str(self.sync_file),
        }


@dataclass(frozen=True)
class SyncResult:
    """Outcome of one spotDL sync command."""

    playlist: str
    folder: str
    sync_file: str
    ok: bool
    dry_run: bool
    command: tuple[str, ...]
    returncode: int | None = None
    duration_seconds: float = 0.0
    error: str | None = None
    hint: str | None = None
    exit_code: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "playlist": self.playlist,
            "folder": self.folder,
            "sync_file": self.sync_file,
            "ok": self.ok,
            "dry_run": self.dry_run,
            "returncode": self.returncode,
            "duration_seconds": round(self.duration_seconds, 3),
            "error": self.error,
            "hint": self.hint,
            "exit_code": self.exit_code,
            "command": list(redact_args(self.command)) if self.command else None,
        }


@dataclass(frozen=True)
class SyncReport:
    """Outcome of a create, single-playlist sync, or library-wide sync."""

    operation: str
    library: str
    dry_run: bool
    results: tuple[SyncResult, ...]
    concurrency: int = 1
    overwrite: bool = False

    @property
    def exit_code(self) -> int:
        for result in self.results:
            if not result.ok:
                return result.exit_code or 1
        return 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "library": self.library,
            "dry_run": self.dry_run,
            "overwrite": self.overwrite,
            "concurrency": self.concurrency,
            "count": len(self.results),
            "results": [result.to_dict() for result in self.results],
        }


@dataclass(frozen=True)
class PlaylistCreatePlan:
    """Validated inputs and destination paths for ``music create``."""

    playlist: str
    query: str
    library: Path
    folder: Path
    sync_file: Path
    cookie_file: Path | None
    executable: str
    folder_exists: bool


class PlaylistFolderExistsError(UsageError):
    """An existing playlist folder needs approval before it is overwritten."""

    def __init__(self, folder: Path, playlist: str) -> None:
        self.folder = folder
        self.playlist = playlist
        super().__init__(
            f"Playlist folder already exists: {folder}",
            hint=(
                "Approve overwriting it when prompted, pass --overwrite, or use "
                f"'heybe music sync {playlist}' to update it in place."
            ),
        )


def validate_playlist_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise UsageError("Playlist name must not be empty.")
    if len(cleaned) > MAX_PLAYLIST_NAME_LENGTH:
        raise UsageError(f"Playlist name must be {MAX_PLAYLIST_NAME_LENGTH} characters or fewer.")
    if cleaned in {".", ".."} or cleaned.startswith("."):
        raise UsageError("Playlist name must not start with a dot or be '.' or '..'.")
    if any(char in cleaned for char in ("/", "\\")) or any(
        ord(char) < 32 or ord(char) == 127 for char in cleaned
    ):
        raise UsageError(
            "Playlist name must be a single folder name without path separators or control characters."
        )
    return cleaned


def validate_query(query: str) -> str:
    cleaned = query.strip()
    if not cleaned:
        raise UsageError("Playlist URL or spotDL query must not be empty.")
    if "\x00" in cleaned:
        raise UsageError("Playlist URL or spotDL query must not contain null bytes.")
    return cleaned


def resolve_library_path(value: str | Path) -> Path:
    raw = str(value).strip()
    if not raw:
        raise UsageError("Music library path must not be empty.")
    if "\x00" in raw:
        raise UsageError("Music library path must not contain null bytes.")
    path = Path(raw).expanduser()
    if path.exists() and not path.is_dir():
        raise UsageError(f"Music library path is not a directory: {path}")
    return path.resolve()


def require_library(value: str | Path) -> Path:
    path = resolve_library_path(value)
    if not path.exists():
        raise NotFoundError(
            f"Music library does not exist: {path}",
            hint="Create it or set [music] library / HEYBE_MUSIC_LIBRARY.",
        )
    return path


def resolve_cookie_file(value: str | Path | None) -> Path | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if "\x00" in raw:
        raise UsageError("Cookie file path must not contain null bytes.")
    path = Path(raw).expanduser()
    if not path.exists():
        raise NotFoundError(
            f"Cookie file does not exist: {path}",
            hint="Export cookies.txt for https://music.youtube.com or update music.cookie_file.",
        )
    if not path.is_file():
        raise UsageError(f"Cookie file is not a file: {path}")
    return path.resolve()


def discover_sync_targets(library: Path | str) -> list[SyncTarget]:
    library_path = require_library(library)
    targets: list[SyncTarget] = []
    for sync_file in sorted(library_path.rglob("*.spotdl")):
        if sync_file.is_file():
            targets.append(SyncTarget(folder=sync_file.parent, sync_file=sync_file))
    return targets


def _spotdl_executable(spotdl: SpotDLAdapter, *, dry_run: bool) -> str:
    if dry_run:
        return spotdl.find() or spotdl.name
    return spotdl.require()


def _run_sync_target(
    target: SyncTarget,
    *,
    query: str | None,
    cookie_file: Path | None,
    spotdl: SpotDLAdapter,
    runner: ProcessRunner,
    executable: str,
    dry_run: bool,
    on_output: Callable[[str, str], None] | None,
    cancel_event: threading.Event | None = None,
) -> SyncResult:
    command = spotdl.sync_command(
        query if query is not None else target.sync_file,
        executable=executable,
        save_file=target.sync_file if query is not None else None,
        cookie_file=cookie_file,
    )
    if dry_run:
        return SyncResult(
            playlist=target.playlist,
            folder=str(target.folder),
            sync_file=str(target.sync_file),
            ok=True,
            dry_run=True,
            command=tuple(command),
        )

    extra_secrets = sensitive_argument_values(command)
    wrapped_output: Callable[[str, str], None] | None = None
    if on_output is not None:

        def _forward(stream_name: str, line: str) -> None:
            on_output(stream_name, redact_text(line, extra_secrets=extra_secrets))

        wrapped_output = _forward

    result = runner.run(
        command,
        cwd=target.folder,
        check=False,
        cancel_event=cancel_event,
        on_output=wrapped_output,
    )
    if result.ok:
        return SyncResult(
            playlist=target.playlist,
            folder=str(target.folder),
            sync_file=str(target.sync_file),
            ok=True,
            dry_run=False,
            command=tuple(command),
            returncode=result.returncode,
            duration_seconds=result.duration_seconds,
        )

    if result.cancelled:
        error = "spotDL sync was cancelled."
        hint = None
        exit_code = 130
    elif result.timed_out:
        error = "spotDL sync timed out."
        hint = "Run spotDL directly to inspect the download or retry later."
        exit_code = 4
    else:
        detail_source = result.stderr.strip() or result.stdout.strip()
        detail = ""
        if detail_source:
            last_line = detail_source.splitlines()[-1][:400]
            detail = f" {redact_text(last_line, extra_secrets=extra_secrets)}"
        error = f"spotDL exited with code {result.returncode}.{detail}"
        hint = "Check spotDL output, the YouTube Music cookie file, and network access."
        exit_code = 1

    return SyncResult(
        playlist=target.playlist,
        folder=str(target.folder),
        sync_file=str(target.sync_file),
        ok=False,
        dry_run=False,
        command=tuple(command),
        returncode=result.returncode,
        duration_seconds=result.duration_seconds,
        error=error,
        hint=hint,
        exit_code=exit_code,
    )


def prepare_create_playlist(
    name: str,
    query: str,
    *,
    library: str | Path,
    cookie_file: str | Path | None = None,
    spotdl: SpotDLAdapter,
    dry_run: bool = False,
) -> PlaylistCreatePlan:
    """Validate creation inputs and describe the target playlist folder."""

    cleaned_name = validate_playlist_name(name)
    cleaned_query = validate_query(query)
    library_path = resolve_library_path(library)
    folder = library_path / cleaned_name
    folder_exists = folder.exists() or folder.is_symlink()
    if folder_exists:
        if folder.is_symlink():
            raise UsageError(
                f"Playlist path must not be a symbolic link: {folder}",
                hint="Use a real folder inside the music library or choose another playlist name.",
            )
        if not folder.is_dir():
            raise UsageError(
                f"Playlist path is not a directory: {folder}",
                hint="Choose another playlist name or remove the existing file.",
            )
    cookie = resolve_cookie_file(cookie_file)
    executable = _spotdl_executable(spotdl, dry_run=dry_run)
    return PlaylistCreatePlan(
        playlist=cleaned_name,
        query=cleaned_query,
        library=library_path,
        folder=folder,
        sync_file=folder / f"{cleaned_name}.spotdl",
        cookie_file=cookie,
        executable=executable,
        folder_exists=folder_exists,
    )


def _clear_playlist_folder(folder: Path) -> None:
    for child in sorted(folder.iterdir(), key=lambda item: item.name):
        if child.is_symlink() or not child.is_dir():
            child.unlink()
        else:
            shutil.rmtree(child)


def create_playlist(
    name: str,
    query: str,
    *,
    library: str | Path,
    cookie_file: str | Path | None = None,
    spotdl: SpotDLAdapter,
    runner: ProcessRunner,
    dry_run: bool = False,
    overwrite: bool = False,
    on_output: Callable[[str, str], None] | None = None,
    on_total: Callable[[int], None] | None = None,
    on_complete: Callable[[SyncResult], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SyncReport:
    plan = prepare_create_playlist(
        name,
        query,
        library=library,
        cookie_file=cookie_file,
        spotdl=spotdl,
        dry_run=dry_run,
    )
    overwriting = plan.folder_exists
    if overwriting and not overwrite and not dry_run:
        raise PlaylistFolderExistsError(plan.folder, plan.playlist)

    if on_total is not None:
        on_total(1)
    created_folder = False
    if not dry_run:
        try:
            plan.library.mkdir(parents=True, exist_ok=True)
            if overwriting:
                _clear_playlist_folder(plan.folder)
            else:
                plan.folder.mkdir()
                created_folder = True
        except FileExistsError as exc:
            raise PlaylistFolderExistsError(plan.folder, plan.playlist) from exc
        except OSError as exc:
            action = "overwrite" if overwriting else "create"
            raise HeybeError(
                f"Could not {action} playlist folder {plan.folder}: {redact_text(str(exc))}"
            ) from exc

    target = SyncTarget(folder=plan.folder, sync_file=plan.sync_file)
    result = _run_sync_target(
        target,
        query=plan.query,
        cookie_file=plan.cookie_file,
        spotdl=spotdl,
        runner=runner,
        executable=plan.executable,
        dry_run=dry_run,
        on_output=on_output,
        cancel_event=cancel_event,
    )
    if on_complete is not None:
        on_complete(result)
    if not result.ok and created_folder:
        try:
            if not plan.sync_file.exists() and not any(plan.folder.iterdir()):
                plan.folder.rmdir()
        except OSError:
            pass
    return SyncReport(
        operation="create",
        library=str(plan.library),
        dry_run=dry_run,
        results=(result,),
        overwrite=overwriting,
    )


def sync_playlist(
    name: str,
    *,
    library: str | Path,
    cookie_file: str | Path | None = None,
    spotdl: SpotDLAdapter,
    runner: ProcessRunner,
    dry_run: bool = False,
    on_output: Callable[[str, str], None] | None = None,
    on_total: Callable[[int], None] | None = None,
    on_complete: Callable[[SyncResult], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SyncReport:
    cleaned_name = validate_playlist_name(name)
    library_path = require_library(library)
    folder = library_path / cleaned_name
    if not folder.exists():
        raise NotFoundError(
            f"Playlist folder does not exist: {folder}",
            hint="Create it with 'heybe music create NAME URL' or check the playlist name.",
        )
    if not folder.is_dir():
        raise UsageError(f"Playlist path is not a directory: {folder}")

    sync_files = sorted(path for path in folder.glob("*.spotdl") if path.is_file())
    if not sync_files:
        raise NotFoundError(
            f"No .spotdl sync file found in playlist folder: {folder}",
            hint="Create one with 'heybe music create NAME URL'.",
        )

    cookie = resolve_cookie_file(cookie_file)
    executable = _spotdl_executable(spotdl, dry_run=dry_run)
    if on_total is not None:
        on_total(len(sync_files))
    cancel = cancel_event or threading.Event()
    results: list[SyncResult] = []
    for sync_file in sync_files:
        result = _run_sync_target(
            SyncTarget(folder=folder, sync_file=sync_file),
            query=None,
            cookie_file=cookie,
            spotdl=spotdl,
            runner=runner,
            executable=executable,
            dry_run=dry_run,
            on_output=on_output,
            cancel_event=cancel,
        )
        results.append(result)
        if on_complete is not None:
            on_complete(result)
    return SyncReport(
        operation="sync",
        library=str(library_path),
        dry_run=dry_run,
        results=tuple(results),
    )


def sync_library(
    *,
    library: str | Path,
    cookie_file: str | Path | None = None,
    spotdl: SpotDLAdapter,
    runner: ProcessRunner,
    dry_run: bool = False,
    concurrency: int = 2,
    on_output: Callable[[str, str], None] | None = None,
    on_total: Callable[[int], None] | None = None,
    on_complete: Callable[[SyncResult], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SyncReport:
    concurrency = validate_concurrency(concurrency)
    library_path = require_library(library)
    targets = discover_sync_targets(library_path)
    if not targets:
        if on_total is not None:
            on_total(0)
        return SyncReport(
            operation="sync-all",
            library=str(library_path),
            dry_run=dry_run,
            results=(),
            concurrency=concurrency,
        )

    cookie = resolve_cookie_file(cookie_file)
    executable = _spotdl_executable(spotdl, dry_run=dry_run)
    if on_total is not None:
        on_total(len(targets))
    cancel = cancel_event or threading.Event()

    grouped: dict[Path, list[tuple[int, SyncTarget]]] = {}
    for index, target in enumerate(targets):
        grouped.setdefault(target.folder, []).append((index, target))

    def _sync_folder(entries: list[tuple[int, SyncTarget]]) -> list[tuple[int, SyncResult]]:
        folder_results: list[tuple[int, SyncResult]] = []
        for index, target in entries:
            result = _run_sync_target(
                target,
                query=None,
                cookie_file=cookie,
                spotdl=spotdl,
                runner=runner,
                executable=executable,
                dry_run=dry_run,
                on_output=on_output,
                cancel_event=cancel,
            )
            folder_results.append((index, result))
            if on_complete is not None:
                on_complete(result)
        return folder_results

    outcomes = run_bounded_batch(
        list(grouped.values()),
        _sync_folder,
        max_workers=concurrency,
        cancel_event=cancel,
    )
    indexed_results: list[tuple[int, SyncResult]] = []
    for outcome in outcomes:
        if outcome.error is not None:
            raise outcome.error
        assert outcome.value is not None
        indexed_results.extend(outcome.value)
    ordered_results = tuple(
        result for _, result in sorted(indexed_results, key=lambda pair: pair[0])
    )
    return SyncReport(
        operation="sync-all",
        library=str(library_path),
        dry_run=dry_run,
        results=ordered_results,
        concurrency=concurrency,
    )
