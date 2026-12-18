"""Sync spotDL playlist folders to mounted MP3-mode devices such as Shokz headphones."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import tempfile
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from heybe.core.errors import (
    ConfigurationError,
    NotFoundError,
    ProcessCancelledError,
    UsageError,
)
from heybe.core.process import run_bounded_batch, validate_concurrency
from heybe.core.redaction import redact_text
from heybe.modules.music.service import require_library

DEVICE_AUDIO_SUFFIXES = frozenset({".aac", ".flac", ".m4a", ".mp3", ".wav"})
DEVICE_FOLDER_MAX_LENGTH = 120
DEVICE_CACHE_FILENAME = ".heybe-sync-cache.json"
_CACHE_VERSION = 1
_CACHE_MAX_BYTES = 4 * 1024 * 1024
_CACHE_FIELDS = (
    "source_size",
    "source_mtime_ns",
    "source_ctime_ns",
    "source_ino",
    "dest_size",
    "dest_mtime_ns",
    "dest_ctime_ns",
)
_CONTENT_CHUNK_SIZE = 1024 * 1024
_DEVICE_WRITE_HINT = "Check available device storage and write permissions."
_PATH_BLOCKER_HINT = "Remove or rename the blocking path inside the managed device folder."
_PATH_INSPECT_HINT = "Check permissions on the managed device folder and retry."
_SYMLINK_HINT = "Remove symbolic links from the managed device folder and retry."
_CANCEL_MESSAGE = "Device sync was cancelled."


@dataclass(frozen=True)
class DeviceFileResult:
    """Outcome of mirroring or pruning one file on the device."""

    playlist: str
    folder: str
    relative_path: str
    source: str | None
    destination: str
    action: str
    size_bytes: int = 0
    ok: bool = True
    error: str | None = None
    hint: str | None = None
    exit_code: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "playlist": self.playlist,
            "folder": self.folder,
            "relative_path": self.relative_path,
            "source": self.source,
            "destination": self.destination,
            "action": self.action,
            "size_bytes": self.size_bytes,
            "ok": self.ok,
            "error": self.error,
            "hint": self.hint,
            "exit_code": self.exit_code,
        }


@dataclass(frozen=True)
class DeviceSyncReport:
    """Outcome of syncing the spotDL playlist folders to a device."""

    library: str
    device: str
    device_folder: str
    target: str
    dry_run: bool
    delete: bool
    concurrency: int
    playlists: tuple[str, ...]
    results: tuple[DeviceFileResult, ...]

    @property
    def count(self) -> int:
        return len(self.playlists)

    def _count(self, action: str) -> int:
        return sum(1 for result in self.results if result.ok and result.action == action)

    @property
    def copied(self) -> int:
        return self._count("copy")

    @property
    def updated(self) -> int:
        return self._count("update")

    @property
    def skipped(self) -> int:
        return self._count("skip")

    @property
    def deleted(self) -> int:
        return self._count("delete")

    @property
    def folders_created(self) -> int:
        return self._count("mkdir")

    @property
    def failed(self) -> int:
        return sum(1 for result in self.results if not result.ok)

    @property
    def bytes_copied(self) -> int:
        if self.dry_run:
            return 0
        return sum(
            result.size_bytes
            for result in self.results
            if result.ok and result.action in {"copy", "update"}
        )

    @property
    def exit_code(self) -> int:
        for result in self.results:
            if not result.ok:
                return result.exit_code or 1
        return 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": "sync-device",
            "library": self.library,
            "device": self.device,
            "device_folder": self.device_folder,
            "target": self.target,
            "dry_run": self.dry_run,
            "delete": self.delete,
            "concurrency": self.concurrency,
            "count": self.count,
            "playlists": list(self.playlists),
            "file_count": len(self.results),
            "copied": self.copied,
            "updated": self.updated,
            "skipped": self.skipped,
            "deleted": self.deleted,
            "folders_created": self.folders_created,
            "failed": self.failed,
            "bytes_copied": self.bytes_copied,
            "results": [result.to_dict() for result in self.results],
        }


@dataclass(frozen=True)
class _CopyTask:
    target_root: Path
    playlist: str
    folder: str
    relative_path: str
    source: Path
    destination: Path
    action: str
    size_bytes: int


@dataclass(frozen=True)
class _MkdirTask:
    target_root: Path
    playlist: str
    folder: str
    relative_path: str
    destination: Path


@dataclass(frozen=True)
class _ScanIssue:
    relative_path: str
    message: str


@dataclass(frozen=True)
class _Discovery:
    playlists: tuple[tuple[Path, str], ...]
    issues: tuple[_ScanIssue, ...]


@dataclass(frozen=True)
class _NameFolding:
    casefold: bool
    unicode: bool


def validate_device_folder_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise UsageError("Device folder name must not be empty.")
    if len(cleaned) > DEVICE_FOLDER_MAX_LENGTH:
        raise UsageError(
            f"Device folder name must be {DEVICE_FOLDER_MAX_LENGTH} characters or fewer."
        )
    if cleaned in {".", ".."} or cleaned.startswith("."):
        raise UsageError("Device folder name must not start with a dot or be '.' or '..'.")
    if any(char in cleaned for char in ("/", "\\")) or any(
        ord(char) < 32 or ord(char) == 127 for char in cleaned
    ):
        raise UsageError(
            "Device folder name must be a single folder name without path separators or "
            "control characters."
        )
    return cleaned


def resolve_device_path(value: str | Path | None) -> Path:
    """Resolve and validate the mounted device root."""

    if value is None:
        raise ConfigurationError(
            "Music device path is not configured.",
            hint=(
                "Set music.device_path ([music] device_path) or HEYBE_MUSIC_DEVICE_PATH, "
                "or pass --device PATH."
            ),
        )
    raw = str(value).strip()
    if not raw:
        raise ConfigurationError(
            "Music device path is not configured.",
            hint=(
                "Set music.device_path ([music] device_path) or HEYBE_MUSIC_DEVICE_PATH, "
                "or pass --device PATH."
            ),
        )
    if "\x00" in raw:
        raise UsageError("Music device path must not contain null bytes.")
    path = Path(raw).expanduser()
    if not path.exists():
        raise NotFoundError(
            f"Music device path does not exist: {path}",
            hint=(
                "Connect the device in MP3 mode and check the mount path, "
                "music.device_path, or --device PATH."
            ),
        )
    if not path.is_dir():
        raise UsageError(f"Music device path is not a directory: {path}")
    return path.resolve()


def _swap_case(name: str) -> str:
    for index, character in enumerate(name):
        swapped = character.swapcase()
        if swapped != character:
            return f"{name[:index]}{swapped}{name[index + 1 :]}"
    return name


def _same_file_probe(path: Path, alternate: Path) -> bool | None:
    if alternate == path:
        return None
    try:
        return os.path.samefile(path, alternate)
    except FileNotFoundError:
        return False
    except OSError:
        return None


def _probe_paths(device_root: Path) -> list[Path]:
    try:
        device_id = device_root.stat().st_dev
    except OSError:
        return [device_root]
    candidates: list[Path] = [device_root]
    if not any(character.isalpha() for character in device_root.name):
        try:
            with os.scandir(device_root) as entries:
                for entry in entries:
                    if any(character.isalpha() for character in entry.name):
                        candidates.append(Path(entry.path))
                        break
        except OSError:
            pass
    for parent in device_root.parents:
        try:
            if parent.stat().st_dev != device_id:
                break
        except OSError:
            break
        candidates.append(parent)
    return candidates


def _detect_casefold_names(device_root: Path) -> bool:
    for path in _probe_paths(device_root):
        name = path.name
        if not name or not any(character.isalpha() for character in name):
            continue
        try:
            alternate = path.with_name(_swap_case(name))
        except ValueError:
            continue
        result = _same_file_probe(path, alternate)
        if result is not None:
            return result
    # No existing alphabetic name could be probed (for example an empty mount
    # with a numeric root); fold conservatively so target aliases are not merged.
    return True


def _detect_unicode_normalized_names(device_root: Path, *, casefold_names: bool) -> bool:
    for path in _probe_paths(device_root):
        name = path.name
        if not name:
            continue
        composed = unicodedata.normalize("NFC", name)
        decomposed = unicodedata.normalize("NFD", name)
        if composed == decomposed:
            continue
        alternate_name = decomposed if name == composed else composed
        try:
            alternate = path.with_name(alternate_name)
        except ValueError:
            continue
        result = _same_file_probe(path, alternate)
        if result is not None:
            return result
    return casefold_names or sys.platform == "darwin"


def _detect_name_folding(device_root: Path) -> _NameFolding:
    casefold_names = _detect_casefold_names(device_root)
    return _NameFolding(
        casefold=casefold_names,
        unicode=_detect_unicode_normalized_names(device_root, casefold_names=casefold_names),
    )


def _path_key(value: str | Path, folding: _NameFolding) -> str:
    parts = [part for part in PurePosixPath(str(value)).parts if part != "."]
    if folding.unicode:
        parts = [unicodedata.normalize("NFC", part) for part in parts]
    if folding.casefold:
        parts = [part.casefold() for part in parts]
    return "/".join(parts)


def _is_under_key(key: str, prefix: str) -> bool:
    return not prefix or key == prefix or key.startswith(prefix + "/")


def _detect_folder_conflicts(
    playlists: tuple[tuple[Path, str], ...],
    folding: _NameFolding,
) -> tuple[dict[str, str], set[str]]:
    prefix_variants: dict[str, dict[str, list[str]]] = {}
    for _source_folder, folder_rel in playlists:
        parts = PurePosixPath(folder_rel).parts
        for length in range(1, len(parts) + 1):
            raw_prefix = PurePosixPath(*parts[:length]).as_posix()
            prefix_key = _path_key(raw_prefix, folding)
            variants = prefix_variants.setdefault(prefix_key, {})
            variants.setdefault(raw_prefix, []).append(folder_rel)

    conflicts: dict[str, str] = {}
    protected_prefixes: set[str] = set()
    for prefix_key, variants in prefix_variants.items():
        if len(variants) < 2:
            continue
        protected_prefixes.add(prefix_key)
        groups = list(variants.values())
        for index, folder_list in enumerate(groups):
            other_folder = groups[(index + 1) % len(groups)][0]
            for folder_rel in folder_list:
                conflicts.setdefault(folder_rel, other_folder)
    return conflicts, protected_prefixes


def _resolve_device_target(
    library: str | Path,
    device_path: str | Path | None,
    device_folder: str,
) -> tuple[Path, Path, str, Path]:
    library_path = require_library(library)
    device_root = resolve_device_path(device_path)
    folder = validate_device_folder_name(device_folder)
    raw_target = device_root / folder
    if raw_target.is_symlink():
        raise UsageError(
            f"Device sync target must not be a symbolic link: {raw_target}",
            hint="Use a real folder under the mounted device path.",
        )
    target_root = raw_target.resolve()
    if (
        target_root == library_path
        or target_root.is_relative_to(library_path)
        or library_path.is_relative_to(target_root)
    ):
        raise UsageError(
            "Device sync folder must not overlap the music library.",
            hint="Set a separate music.device_path or choose another music.device_folder.",
        )
    if raw_target.exists() and not raw_target.is_dir():
        raise UsageError(f"Device sync target is not a directory: {raw_target}")
    return library_path, device_root, folder, target_root


def _discover_playlists(library_path: Path) -> _Discovery:
    playlists: list[tuple[Path, str]] = []
    issues: list[_ScanIssue] = []

    def _on_error(exc: OSError) -> None:
        filename = getattr(exc, "filename", None) or library_path
        try:
            relative = Path(filename).relative_to(library_path).as_posix()
        except (TypeError, ValueError):
            relative = "."
        issues.append(
            _ScanIssue(
                relative_path=relative,
                message=f"Could not scan {relative}: {redact_text(str(exc))}",
            )
        )

    for dirpath, dirnames, filenames in os.walk(
        library_path, topdown=True, onerror=_on_error, followlinks=False
    ):
        current = Path(dirpath)
        kept_dirs: list[str] = []
        for name in sorted(dirnames):
            candidate = current / name
            relative = candidate.relative_to(library_path).as_posix()
            try:
                symlink = candidate.is_symlink()
            except OSError as exc:
                issues.append(
                    _ScanIssue(
                        relative_path=relative,
                        message=(
                            f"Could not inspect directory {relative}: {redact_text(str(exc))}"
                        ),
                    )
                )
                continue
            if symlink:
                issues.append(
                    _ScanIssue(
                        relative_path=relative,
                        message=(
                            f"Skipped symlinked directory during playlist discovery: {relative}"
                        ),
                    )
                )
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs

        spotdl_names = [name for name in sorted(filenames) if name.endswith(".spotdl")]
        if current == library_path and spotdl_names:
            raise UsageError(
                "Root-level .spotdl files are not supported for device sync.",
                hint="Move each playlist into its own folder inside music.library.",
            )

        valid_sync = False
        for name in spotdl_names:
            candidate = current / name
            relative = candidate.relative_to(library_path).as_posix()
            try:
                symlink = candidate.is_symlink()
            except OSError as exc:
                issues.append(
                    _ScanIssue(
                        relative_path=relative,
                        message=(f"Could not inspect {relative}: {redact_text(str(exc))}"),
                    )
                )
                continue
            if symlink:
                issues.append(
                    _ScanIssue(
                        relative_path=relative,
                        message=(
                            f"Skipped symlinked .spotdl file during playlist discovery: {relative}"
                        ),
                    )
                )
                continue
            try:
                is_file = candidate.is_file()
            except OSError as exc:
                issues.append(
                    _ScanIssue(
                        relative_path=relative,
                        message=(f"Could not inspect {relative}: {redact_text(str(exc))}"),
                    )
                )
                continue
            if is_file:
                valid_sync = True
        if valid_sync:
            relative = current.relative_to(library_path).as_posix()
            playlists.append((current, relative))

    playlists.sort(key=lambda item: item[1])
    return _Discovery(tuple(playlists), tuple(issues))


def _source_audio_files(folder: Path) -> list[Path]:
    return sorted(
        (
            path
            for path in folder.iterdir()
            if path.is_file()
            and not path.is_symlink()
            and not path.name.startswith(".")
            and path.suffix.lower() in DEVICE_AUDIO_SUFFIXES
        ),
        key=lambda path: (
            unicodedata.normalize("NFC", path.name).casefold(),
            path.name,
        ),
    )


def _same_content(left: Path, right: Path) -> bool:
    try:
        with left.open("rb") as left_file, right.open("rb") as right_file:
            while True:
                left_chunk = left_file.read(_CONTENT_CHUNK_SIZE)
                right_chunk = right_file.read(_CONTENT_CHUNK_SIZE)
                if left_chunk != right_chunk:
                    return False
                if not left_chunk:
                    return True
    except OSError:
        return False


def _cache_fields(source_stat: os.stat_result, dest_stat: os.stat_result) -> dict[str, int]:
    return {
        "source_size": int(source_stat.st_size),
        "source_mtime_ns": int(source_stat.st_mtime_ns),
        "source_ctime_ns": int(source_stat.st_ctime_ns),
        "source_ino": int(source_stat.st_ino),
        "dest_size": int(dest_stat.st_size),
        "dest_mtime_ns": int(dest_stat.st_mtime_ns),
        "dest_ctime_ns": int(dest_stat.st_ctime_ns),
    }


def _cache_matches(
    entry: dict[str, int] | None,
    source_stat: os.stat_result,
    dest_stat: os.stat_result,
) -> bool:
    if entry is None:
        return False
    return all(
        entry.get(field) == value for field, value in _cache_fields(source_stat, dest_stat).items()
    )


def _load_cache(target_root: Path) -> dict[str, dict[str, int]]:
    cache_path = target_root / DEVICE_CACHE_FILENAME
    try:
        if cache_path.is_symlink() or not cache_path.is_file():
            return {}
        if cache_path.stat().st_size > _CACHE_MAX_BYTES:
            return {}
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict) or data.get("version") != _CACHE_VERSION:
        return {}
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, dict):
        return {}
    entries: dict[str, dict[str, int]] = {}
    for key, raw_entry in raw_entries.items():
        if not isinstance(key, str) or not isinstance(raw_entry, dict):
            continue
        if not all(
            isinstance(raw_entry.get(field), int) and not isinstance(raw_entry.get(field), bool)
            for field in _CACHE_FIELDS
        ):
            continue
        entries[key] = {field: int(raw_entry[field]) for field in _CACHE_FIELDS}
    return entries


def _save_cache(target_root: Path, entries: dict[str, dict[str, int]]) -> None:
    temp_path: str | None = None
    try:
        if not target_root.is_dir():
            return
        cache_path = target_root / DEVICE_CACHE_FILENAME
        if cache_path.is_symlink() or (cache_path.exists() and not cache_path.is_file()):
            return
        if not entries and not cache_path.exists():
            return
        payload = json.dumps(
            {"version": _CACHE_VERSION, "entries": entries},
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        fd, temp_path = tempfile.mkstemp(
            prefix=".heybe-cache-",
            suffix=".tmp",
            dir=target_root,
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(temp_path, cache_path)
        temp_path = None
    except OSError:
        pass
    finally:
        if temp_path is not None:
            with contextlib.suppress(OSError):
                os.unlink(temp_path)


def _destination_action(
    source: Path,
    source_stat: os.stat_result,
    destination: Path,
    cached_entry: dict[str, int] | None = None,
) -> str:
    if destination.is_symlink():
        return "update"
    try:
        dest_stat = destination.stat()
    except FileNotFoundError:
        return "copy"
    except OSError:
        return "update"
    try:
        if not destination.is_file():
            return "update"
    except OSError:
        return "update"
    if dest_stat.st_size != source_stat.st_size:
        return "update"
    if _cache_matches(cached_entry, source_stat, dest_stat):
        return "skip"
    if _same_content(source, destination):
        return "skip"
    return "update"


def _validate_managed_path(
    target_root: Path,
    path: Path,
    *,
    expect_dir: bool,
) -> tuple[str | None, str | None]:
    try:
        target_is_symlink = target_root.is_symlink()
    except OSError as exc:
        return (
            f"could not inspect managed device folder: {redact_text(str(exc))}",
            _PATH_INSPECT_HINT,
        )
    if target_is_symlink:
        return "managed device folder is a symbolic link", _SYMLINK_HINT
    try:
        relative = path.relative_to(target_root)
    except ValueError:
        return "path is outside the managed device folder", _PATH_BLOCKER_HINT
    if not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
        return "path escapes the managed device folder", _PATH_BLOCKER_HINT
    current = target_root
    last_index = len(relative.parts) - 1
    for index, part in enumerate(relative.parts):
        current = current / part
        last = index == last_index
        try:
            if current.is_symlink():
                if last:
                    kind = "directory" if expect_dir or current.is_dir() else "file"
                    return (
                        f"refuses to use symbolic link {kind}: {relative.as_posix()}",
                        _SYMLINK_HINT,
                    )
                return (
                    f"path component is a symbolic link: {relative.as_posix()}",
                    _SYMLINK_HINT,
                )
            if expect_dir:
                exists = current.exists()
                if exists and not current.is_dir():
                    return (
                        f"path is not a directory: {relative.as_posix()}",
                        _PATH_BLOCKER_HINT,
                    )
            elif last:
                exists = current.exists()
                if exists and current.is_dir():
                    return (
                        f"destination is a directory: {relative.as_posix()}",
                        _PATH_BLOCKER_HINT,
                    )
            else:
                exists = current.exists()
                if exists and not current.is_dir():
                    return (
                        f"path component is not a directory: {relative.as_posix()}",
                        _PATH_BLOCKER_HINT,
                    )
        except OSError as exc:
            return (
                f"could not inspect managed path {relative.as_posix()}: {redact_text(str(exc))}",
                _PATH_INSPECT_HINT,
            )
    return None, None


def _check_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ProcessCancelledError(_CANCEL_MESSAGE)


def _copy_failure(
    task: _CopyTask,
    error: Exception,
    *,
    hint: str = _DEVICE_WRITE_HINT,
) -> DeviceFileResult:
    detail = redact_text(str(error))
    return DeviceFileResult(
        playlist=task.playlist,
        folder=task.folder,
        relative_path=task.relative_path,
        source=str(task.source),
        destination=str(task.destination),
        action=task.action,
        size_bytes=task.size_bytes,
        ok=False,
        error=f"Could not {task.action} {task.relative_path}: {detail}",
        hint=hint,
        exit_code=1,
    )


def _copy_device_file(
    task: _CopyTask,
    *,
    dry_run: bool = False,
    cancel_event: threading.Event | None = None,
) -> DeviceFileResult:
    _check_cancelled(cancel_event)
    path_error, path_hint = _validate_managed_path(
        task.target_root,
        task.destination,
        expect_dir=False,
    )
    if path_error is not None:
        return _copy_failure(
            task,
            ValueError(path_error),
            hint=path_hint or _PATH_BLOCKER_HINT,
        )
    if dry_run:
        _check_cancelled(cancel_event)
        return DeviceFileResult(
            playlist=task.playlist,
            folder=task.folder,
            relative_path=task.relative_path,
            source=str(task.source),
            destination=str(task.destination),
            action=task.action,
            size_bytes=task.size_bytes,
        )

    temp_path: str | None = None
    try:
        _check_cancelled(cancel_event)
        task.destination.parent.mkdir(parents=True, exist_ok=True)
        _check_cancelled(cancel_event)
        fd, temp_path = tempfile.mkstemp(
            prefix=".heybe-",
            suffix=".tmp",
            dir=task.destination.parent,
        )
        os.close(fd)
        shutil.copy2(task.source, temp_path)
        _check_cancelled(cancel_event)
        os.replace(temp_path, task.destination)
        temp_path = None
    except ProcessCancelledError:
        raise
    except OSError as exc:
        return _copy_failure(task, exc)
    finally:
        if temp_path is not None:
            with contextlib.suppress(OSError):
                os.unlink(temp_path)
    return DeviceFileResult(
        playlist=task.playlist,
        folder=task.folder,
        relative_path=task.relative_path,
        source=str(task.source),
        destination=str(task.destination),
        action=task.action,
        size_bytes=task.size_bytes,
    )


def _find_stale_audio_files(
    target_root: Path,
    expected_keys: set[str],
    protected_prefixes: set[str],
    *,
    folding: _NameFolding,
) -> tuple[list[tuple[Path, str]], list[_ScanIssue]]:
    if not target_root.exists():
        return [], []
    stale: list[tuple[Path, str]] = []
    issues: list[_ScanIssue] = []

    def _on_error(exc: OSError) -> None:
        filename = getattr(exc, "filename", None) or target_root
        try:
            relative = Path(filename).relative_to(target_root).as_posix()
        except (TypeError, ValueError):
            relative = "."
        issues.append(
            _ScanIssue(
                relative_path=relative,
                message=f"Could not scan {relative}: {redact_text(str(exc))}",
            )
        )

    for dirpath, dirnames, filenames in os.walk(
        target_root, topdown=True, onerror=_on_error, followlinks=False
    ):
        current = Path(dirpath)
        kept_dirs: list[str] = []
        for name in sorted(dirnames):
            candidate = current / name
            relative_dir = candidate.relative_to(target_root).as_posix()
            try:
                if candidate.is_symlink():
                    continue
            except OSError as exc:
                issues.append(
                    _ScanIssue(
                        relative_path=relative_dir,
                        message=(f"Could not inspect {relative_dir}: {redact_text(str(exc))}"),
                    )
                )
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs
        for filename in sorted(filenames):
            path = current / filename
            if path.suffix.lower() not in DEVICE_AUDIO_SUFFIXES:
                continue
            relative_path = path.relative_to(target_root).as_posix()
            try:
                if path.is_symlink() or not path.is_file():
                    continue
            except OSError as exc:
                issues.append(
                    _ScanIssue(
                        relative_path=relative_path,
                        message=(f"Could not inspect {relative_path}: {redact_text(str(exc))}"),
                    )
                )
                continue
            key = _path_key(relative_path, folding)
            if key in expected_keys:
                continue
            if any(_is_under_key(key, prefix) for prefix in protected_prefixes):
                continue
            stale.append((path, relative_path))
    return (
        sorted(stale, key=lambda item: (_path_key(item[1], folding), item[1])),
        sorted(issues, key=lambda issue: (issue.relative_path, issue.message)),
    )


def _prune_empty_directories(
    target_root: Path,
    keep_dirs: set[str],
    protected_prefixes: set[str],
    *,
    folding: _NameFolding,
    cancel_event: threading.Event | None = None,
) -> None:
    if not target_root.exists():
        return
    for dirpath, _dirnames, _filenames in os.walk(target_root, topdown=False, followlinks=False):
        _check_cancelled(cancel_event)
        current = Path(dirpath)
        try:
            if current == target_root or current.is_symlink():
                continue
        except OSError:
            continue
        relative_path = current.relative_to(target_root).as_posix()
        key = _path_key(relative_path, folding)
        if key in keep_dirs:
            continue
        if any(_is_under_key(key, prefix) for prefix in protected_prefixes):
            continue
        try:
            if not any(current.iterdir()):
                _check_cancelled(cancel_event)
                current.rmdir()
                _check_cancelled(cancel_event)
        except ProcessCancelledError:
            raise
        except OSError:
            continue


def _delete_device_file(
    path: Path,
    relative_path: str,
    *,
    size_bytes: int,
    dry_run: bool,
    cancel_event: threading.Event | None = None,
) -> DeviceFileResult:
    relative = PurePosixPath(relative_path)
    parent = relative.parent
    if str(parent) == ".":
        folder = "."
        playlist = ""
    else:
        folder = parent.as_posix()
        playlist = parent.name
    if dry_run:
        return DeviceFileResult(
            playlist=playlist,
            folder=folder,
            relative_path=relative_path,
            source=None,
            destination=str(path),
            action="delete",
            size_bytes=size_bytes,
        )
    _check_cancelled(cancel_event)
    try:
        path.unlink()
    except OSError as exc:
        return DeviceFileResult(
            playlist=playlist,
            folder=folder,
            relative_path=relative_path,
            source=None,
            destination=str(path),
            action="delete",
            size_bytes=size_bytes,
            ok=False,
            error=f"Could not delete {relative_path}: {redact_text(str(exc))}",
            hint=_DEVICE_WRITE_HINT,
            exit_code=1,
        )
    return DeviceFileResult(
        playlist=playlist,
        folder=folder,
        relative_path=relative_path,
        source=None,
        destination=str(path),
        action="delete",
        size_bytes=size_bytes,
    )


def _create_device_folder(
    task: _MkdirTask,
    *,
    dry_run: bool = False,
    cancel_event: threading.Event | None = None,
) -> DeviceFileResult:
    _check_cancelled(cancel_event)
    path_error, path_hint = _validate_managed_path(
        task.target_root,
        task.destination,
        expect_dir=True,
    )
    if path_error is not None:
        return DeviceFileResult(
            playlist=task.playlist,
            folder=task.folder,
            relative_path=task.relative_path,
            source=None,
            destination=str(task.destination),
            action="mkdir",
            ok=False,
            error=f"Could not create folder {task.relative_path}: {path_error}",
            hint=path_hint or _PATH_BLOCKER_HINT,
            exit_code=1,
        )
    _check_cancelled(cancel_event)
    if dry_run:
        return DeviceFileResult(
            playlist=task.playlist,
            folder=task.folder,
            relative_path=task.relative_path,
            source=None,
            destination=str(task.destination),
            action="mkdir",
        )
    try:
        _check_cancelled(cancel_event)
        task.destination.mkdir(parents=True, exist_ok=True)
        _check_cancelled(cancel_event)
    except ProcessCancelledError:
        raise
    except OSError as exc:
        return DeviceFileResult(
            playlist=task.playlist,
            folder=task.folder,
            relative_path=task.relative_path,
            source=None,
            destination=str(task.destination),
            action="mkdir",
            ok=False,
            error=(f"Could not create folder {task.relative_path}: {redact_text(str(exc))}"),
            hint=_DEVICE_WRITE_HINT,
            exit_code=1,
        )
    return DeviceFileResult(
        playlist=task.playlist,
        folder=task.folder,
        relative_path=task.relative_path,
        source=None,
        destination=str(task.destination),
        action="mkdir",
    )


def _relative_folder_playlist(relative_path: str) -> tuple[str, str]:
    relative = PurePosixPath(relative_path)
    parent = relative.parent
    if str(parent) == ".":
        return ".", ""
    return parent.as_posix(), parent.name


def _scan_result(issue: _ScanIssue, target_root: Path) -> DeviceFileResult:
    relative = issue.relative_path or "."
    folder, playlist = _relative_folder_playlist(relative)
    destination = target_root if relative == "." else target_root / relative
    return DeviceFileResult(
        playlist=playlist,
        folder=folder,
        relative_path=relative,
        source=None,
        destination=str(destination),
        action="scan",
        ok=False,
        error=issue.message,
        hint="Check music library permissions and path.",
        exit_code=1,
    )


def _target_scan_result(issue: _ScanIssue, target_root: Path) -> DeviceFileResult:
    relative = issue.relative_path or "."
    folder, playlist = _relative_folder_playlist(relative)
    destination = target_root if relative == "." else target_root / relative
    return DeviceFileResult(
        playlist=playlist,
        folder=folder,
        relative_path=relative,
        source=None,
        destination=str(destination),
        action="scan",
        ok=False,
        error=issue.message,
        hint=_PATH_INSPECT_HINT,
        exit_code=1,
    )


def _mkdir_failure(task: _MkdirTask, error: Exception) -> DeviceFileResult:
    return DeviceFileResult(
        playlist=task.playlist,
        folder=task.folder,
        relative_path=task.relative_path,
        source=None,
        destination=str(task.destination),
        action="mkdir",
        ok=False,
        error=(f"Could not create folder {task.relative_path}: {redact_text(str(error))}"),
        hint=_DEVICE_WRITE_HINT,
        exit_code=1,
    )


def sync_device(
    *,
    library: str | Path,
    device_path: str | Path | None,
    device_folder: str = "Heybe",
    dry_run: bool = False,
    delete: bool = False,
    concurrency: int = 2,
    on_total: Callable[[int], None] | None = None,
    on_complete: Callable[[DeviceFileResult], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> DeviceSyncReport:
    """Mirror every spotDL playlist folder under the managed device folder."""

    concurrency = validate_concurrency(concurrency)
    cancel = cancel_event or threading.Event()
    _check_cancelled(cancel)
    library_path, device_root, folder_name, target_root = _resolve_device_target(
        library, device_path, device_folder
    )
    folding = _detect_name_folding(device_root)
    discovery = _discover_playlists(library_path)
    if discovery.issues and delete:
        details = "; ".join(issue.message for issue in discovery.issues)
        raise UsageError(
            "Could not completely scan the music library; refusing to prune the device folder.",
            hint=f"{details} Fix library access and retry.",
        )
    playlists = discovery.playlists
    playlist_names = tuple(relative for _folder, relative in playlists)
    if delete and not playlists:
        raise UsageError(
            "Refusing to prune the device folder because no .spotdl playlists were "
            "found in the music library.",
            hint="Check music.library or remove the managed device folder manually.",
        )

    cache_entries = _load_cache(target_root)
    folder_conflicts, folder_protected_prefixes = _detect_folder_conflicts(playlists, folding)

    playlist_entries: list[dict[str, Any]] = []
    source_records: list[dict[str, Any]] = []
    for source_folder, folder_rel in playlists:
        playlist = source_folder.name
        destination_folder = target_root / folder_rel
        if folder_rel in folder_conflicts:
            other_folder = folder_conflicts[folder_rel]
            playlist_entries.append(
                {
                    "playlist": playlist,
                    "folder": folder_rel,
                    "destination_folder": destination_folder,
                    "error": (
                        f"Destination folder collision: {folder_rel} conflicts with "
                        f"{other_folder} after case/Unicode normalization."
                    ),
                    "hint": "Rename one of the colliding playlist folders.",
                    "file_indices": [],
                }
            )
            continue
        try:
            source_files = _source_audio_files(source_folder)
        except OSError as exc:
            playlist_entries.append(
                {
                    "playlist": playlist,
                    "folder": folder_rel,
                    "destination_folder": destination_folder,
                    "error": (
                        f"Could not read playlist folder {folder_rel}: {redact_text(str(exc))}"
                    ),
                    "hint": "Check music library permissions.",
                    "file_indices": [],
                }
            )
            continue
        file_indices: list[int] = []
        for path in source_files:
            record_index = len(source_records)
            source_records.append(
                {
                    "playlist": playlist,
                    "folder": folder_rel,
                    "relative_path": f"{folder_rel}/{path.name}",
                    "path": path,
                }
            )
            file_indices.append(record_index)
        playlist_entries.append(
            {
                "playlist": playlist,
                "folder": folder_rel,
                "destination_folder": destination_folder,
                "error": None,
                "hint": None,
                "file_indices": file_indices,
            }
        )

    first_by_key: dict[str, int] = {}
    conflicts: dict[int, str] = {}
    for record_index, record in enumerate(source_records):
        key = _path_key(record["relative_path"], folding)
        record["key"] = key
        first_index = first_by_key.get(key)
        if first_index is None:
            first_by_key[key] = record_index
            continue
        first_path = source_records[first_index]["relative_path"]
        conflicts.setdefault(record_index, first_path)
        conflicts.setdefault(first_index, record["relative_path"])
    expected_keys = set(first_by_key)

    protected_prefixes: set[str] = set(folder_protected_prefixes)
    planned: list[dict[str, Any]] = []
    copy_tasks: list[tuple[int, _CopyTask]] = []
    mkdir_tasks: list[tuple[int, _MkdirTask]] = []
    cache_source_stats: dict[str, os.stat_result] = {}

    for entry in playlist_entries:
        playlist = entry["playlist"]
        folder = entry["folder"]
        destination_folder = entry["destination_folder"]
        if entry["error"] is not None:
            protected_prefixes.add(_path_key(folder, folding))
            planned.append(
                {
                    "result": DeviceFileResult(
                        playlist=playlist,
                        folder=folder,
                        relative_path=folder,
                        source=None,
                        destination=str(destination_folder),
                        action="scan",
                        ok=False,
                        error=entry["error"],
                        hint=entry["hint"] or "Check music library permissions.",
                        exit_code=1,
                    )
                }
            )
            continue
        if not entry["file_indices"]:
            path_error, path_hint = _validate_managed_path(
                target_root, destination_folder, expect_dir=True
            )
            if path_error is not None:
                planned.append(
                    {
                        "result": DeviceFileResult(
                            playlist=playlist,
                            folder=folder,
                            relative_path=folder,
                            source=None,
                            destination=str(destination_folder),
                            action="mkdir",
                            ok=False,
                            error=(f"Could not create folder {folder}: {path_error}"),
                            hint=path_hint or _PATH_BLOCKER_HINT,
                            exit_code=1,
                        )
                    }
                )
            elif not destination_folder.exists():
                task = _MkdirTask(
                    target_root=target_root,
                    playlist=playlist,
                    folder=folder,
                    relative_path=folder,
                    destination=destination_folder,
                )
                order_index = len(planned)
                planned.append({"mkdir_task": task})
                mkdir_tasks.append((order_index, task))
            continue

        for record_index in entry["file_indices"]:
            record = source_records[record_index]
            relative_path = record["relative_path"]
            source_path = record["path"]
            destination = target_root / relative_path
            if record_index in conflicts:
                other = conflicts[record_index]
                planned.append(
                    {
                        "result": DeviceFileResult(
                            playlist=playlist,
                            folder=folder,
                            relative_path=relative_path,
                            source=str(source_path),
                            destination=str(destination),
                            action="copy",
                            ok=False,
                            error=(
                                f"Destination name collision: {relative_path} "
                                f"conflicts with {other} after case/Unicode "
                                "normalization."
                            ),
                            hint="Rename one of the colliding audio files.",
                            exit_code=1,
                        )
                    }
                )
                continue
            path_error, path_hint = _validate_managed_path(
                target_root, destination, expect_dir=False
            )
            if path_error is not None:
                planned.append(
                    {
                        "result": DeviceFileResult(
                            playlist=playlist,
                            folder=folder,
                            relative_path=relative_path,
                            source=str(source_path),
                            destination=str(destination),
                            action="copy",
                            ok=False,
                            error=f"Could not sync {relative_path}: {path_error}",
                            hint=path_hint or _PATH_BLOCKER_HINT,
                            exit_code=1,
                        )
                    }
                )
                continue
            try:
                source_stat = source_path.stat()
            except OSError as exc:
                planned.append(
                    {
                        "result": DeviceFileResult(
                            playlist=playlist,
                            folder=folder,
                            relative_path=relative_path,
                            source=str(source_path),
                            destination=str(destination),
                            action="copy",
                            ok=False,
                            error=(f"Could not read {relative_path}: {redact_text(str(exc))}"),
                            hint="Check music library permissions.",
                            exit_code=1,
                        )
                    }
                )
                continue
            action = _destination_action(
                source_path,
                source_stat,
                destination,
                cache_entries.get(relative_path),
            )
            cache_source_stats[relative_path] = source_stat
            if action == "skip":
                planned.append(
                    {
                        "result": DeviceFileResult(
                            playlist=playlist,
                            folder=folder,
                            relative_path=relative_path,
                            source=str(source_path),
                            destination=str(destination),
                            action=action,
                            size_bytes=source_stat.st_size,
                        )
                    }
                )
                continue
            task = _CopyTask(
                target_root=target_root,
                playlist=playlist,
                folder=folder,
                relative_path=relative_path,
                source=source_path,
                destination=destination,
                action=action,
                size_bytes=source_stat.st_size,
            )
            order_index = len(planned)
            planned.append({"copy_task": task})
            copy_tasks.append((order_index, task))

    if delete:
        stale, target_scan_issues = _find_stale_audio_files(
            target_root,
            expected_keys,
            protected_prefixes,
            folding=folding,
        )
    else:
        stale, target_scan_issues = [], []
    work_count = len(copy_tasks) + len(mkdir_tasks) + len(stale)
    if on_total is not None:
        on_total(work_count)
    _check_cancelled(cancel)

    task_results: dict[int, DeviceFileResult] = {}

    if copy_tasks:

        def _run_copy(item: tuple[int, _CopyTask]) -> DeviceFileResult:
            _order_index, task = item
            return _copy_device_file(task, dry_run=dry_run, cancel_event=cancel)

        def _copy_finished(outcome: Any) -> None:
            if isinstance(outcome.error, ProcessCancelledError):
                return
            order_index, task = outcome.item
            if outcome.error is not None:
                result = _copy_failure(task, outcome.error)
            else:
                assert outcome.value is not None
                result = outcome.value
            task_results[order_index] = result
            if on_complete is not None:
                on_complete(result)

        outcomes = run_bounded_batch(
            copy_tasks,
            _run_copy,
            max_workers=concurrency,
            cancel_event=cancel,
            on_complete=_copy_finished,
        )
        _check_cancelled(cancel)
        for (order_index, task), outcome in zip(copy_tasks, outcomes, strict=True):
            if isinstance(outcome.error, ProcessCancelledError):
                raise ProcessCancelledError(_CANCEL_MESSAGE)
            if order_index in task_results:
                continue
            if outcome.error is not None:
                task_results[order_index] = _copy_failure(task, outcome.error)
            else:
                assert outcome.value is not None
                task_results[order_index] = outcome.value

    if mkdir_tasks:
        _check_cancelled(cancel)

        def _run_mkdir(item: tuple[int, _MkdirTask]) -> DeviceFileResult:
            _order_index, task = item
            return _create_device_folder(task, dry_run=dry_run, cancel_event=cancel)

        def _mkdir_finished(outcome: Any) -> None:
            if isinstance(outcome.error, ProcessCancelledError):
                return
            order_index, task = outcome.item
            if outcome.error is not None:
                result = _mkdir_failure(task, outcome.error)
            else:
                assert outcome.value is not None
                result = outcome.value
            task_results[order_index] = result
            if on_complete is not None:
                on_complete(result)

        outcomes = run_bounded_batch(
            mkdir_tasks,
            _run_mkdir,
            max_workers=concurrency,
            cancel_event=cancel,
            on_complete=_mkdir_finished,
        )
        _check_cancelled(cancel)
        for (order_index, task), outcome in zip(mkdir_tasks, outcomes, strict=True):
            if isinstance(outcome.error, ProcessCancelledError):
                raise ProcessCancelledError(_CANCEL_MESSAGE)
            if order_index in task_results:
                continue
            if outcome.error is not None:
                task_results[order_index] = _mkdir_failure(task, outcome.error)
            else:
                assert outcome.value is not None
                task_results[order_index] = outcome.value

    results: list[DeviceFileResult] = [
        _scan_result(issue, target_root) for issue in discovery.issues
    ]
    results.extend(_target_scan_result(issue, target_root) for issue in target_scan_issues)
    for order_index, entry in enumerate(planned):
        if "result" in entry:
            results.append(entry["result"])
        else:
            assert order_index in task_results
            results.append(task_results[order_index])

    for path, relative_path in stale:
        _check_cancelled(cancel)
        try:
            size_bytes = path.stat().st_size
        except OSError:
            size_bytes = 0
        path_error, path_hint = _validate_managed_path(target_root, path, expect_dir=False)
        if path_error is not None:
            folder, playlist = _relative_folder_playlist(relative_path)
            result = DeviceFileResult(
                playlist=playlist,
                folder=folder,
                relative_path=relative_path,
                source=None,
                destination=str(path),
                action="delete",
                size_bytes=size_bytes,
                ok=False,
                error=f"Could not delete {relative_path}: {path_error}",
                hint=path_hint or _PATH_BLOCKER_HINT,
                exit_code=1,
            )
        else:
            result = _delete_device_file(
                path,
                relative_path,
                size_bytes=size_bytes,
                dry_run=dry_run,
                cancel_event=cancel,
            )
        results.append(result)
        if on_complete is not None:
            on_complete(result)

    if delete and not dry_run:
        _check_cancelled(cancel)
        keep_dirs = {_path_key(folder_rel, folding) for _source, folder_rel in playlists}
        _prune_empty_directories(
            target_root,
            keep_dirs,
            protected_prefixes,
            folding=folding,
            cancel_event=cancel,
        )
        _check_cancelled(cancel)

    if not dry_run:
        new_cache: dict[str, dict[str, int]] = {}
        for result in results:
            if not result.ok or result.action not in {"skip", "copy", "update"}:
                continue
            source_stat = cache_source_stats.get(result.relative_path)
            if source_stat is None:
                continue
            try:
                dest_stat = Path(result.destination).stat()
            except OSError:
                continue
            if dest_stat.st_size != source_stat.st_size:
                continue
            new_cache[result.relative_path] = _cache_fields(source_stat, dest_stat)
        if new_cache != cache_entries:
            _save_cache(target_root, new_cache)

    return DeviceSyncReport(
        library=str(library_path),
        device=str(device_root),
        device_folder=folder_name,
        target=str(target_root),
        dry_run=dry_run,
        delete=delete,
        concurrency=concurrency,
        playlists=playlist_names,
        results=tuple(results),
    )
