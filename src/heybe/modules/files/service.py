"""Read-only filesystem inspection utilities."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from heybe.core.errors import NotFoundError, UsageError
from heybe.core.process import run_bounded_batch, validate_concurrency

DEFAULT_CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class ScannedFile:
    path: Path
    size_bytes: int


@dataclass(frozen=True)
class LargestResult:
    root: Path
    limit: int
    files: list[ScannedFile]
    total_scanned: int
    total_bytes: int
    skipped: int


@dataclass(frozen=True)
class DuplicateGroup:
    size_bytes: int
    sha256: str
    files: list[Path]


@dataclass(frozen=True)
class DuplicateResult:
    root: Path
    groups: list[DuplicateGroup]
    total_scanned: int
    skipped: int
    duplicate_files: int
    reclaimable_bytes: int
    concurrency: int = 1


@dataclass(frozen=True)
class ChecksumResult:
    path: Path
    algorithm: str
    digest: str
    size_bytes: int


def _validate_root(path: str | Path) -> Path:
    root = Path(path).expanduser()
    if not root.exists():
        raise NotFoundError(f"Path does not exist: {root}")
    return root


def _scan_files(root: Path) -> tuple[list[Path], int]:
    files: list[Path] = []
    skipped = 0
    if root.is_file():
        return [root], 0
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            with os.scandir(directory) as iterator:
                entries = list(iterator)
        except OSError:
            skipped += 1
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    files.append(Path(entry.path))
            except OSError:
                skipped += 1
    return files, skipped


def find_largest(path: str | Path, *, limit: int = 20) -> LargestResult:
    """Find the largest regular files beneath a path."""

    if limit < 1:
        raise UsageError("--limit must be at least 1.")
    root = _validate_root(path)
    files, skipped = _scan_files(root)
    scanned: list[ScannedFile] = []
    total_bytes = 0
    for file_path in files:
        try:
            stat = file_path.stat()
        except OSError:
            skipped += 1
            continue
        if not file_path.is_file():
            continue
        scanned.append(ScannedFile(path=file_path, size_bytes=stat.st_size))
        total_bytes += stat.st_size
    scanned.sort(key=lambda item: (-item.size_bytes, str(item.path)))
    return LargestResult(
        root=root,
        limit=limit,
        files=scanned[:limit],
        total_scanned=len(scanned),
        total_bytes=total_bytes,
        skipped=skipped,
    )


def hash_file(
    path: str | Path,
    *,
    algorithm: str = "sha256",
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    on_bytes_read: Callable[[int], None] | None = None,
) -> str:
    """Hash a file by streaming chunks into hashlib."""

    try:
        digest = hashlib.new(algorithm)
    except (ValueError, TypeError) as exc:
        raise UsageError(f"Unsupported hash algorithm: {algorithm}") from exc
    file_path = Path(path).expanduser()
    if not file_path.exists():
        raise NotFoundError(f"File does not exist: {file_path}")
    if not file_path.is_file():
        raise UsageError(f"Path is not a file: {file_path}")
    try:
        with file_path.open("rb") as handle:
            while chunk := handle.read(chunk_size):
                digest.update(chunk)
                if on_bytes_read is not None:
                    on_bytes_read(len(chunk))
    except OSError as exc:
        raise UsageError(f"Could not read file {file_path}: {exc}") from exc
    return digest.hexdigest()


def find_duplicates(
    path: str | Path,
    *,
    concurrency: int = 2,
    on_total: Callable[[int], None] | None = None,
    on_complete: Callable[[Path], None] | None = None,
) -> DuplicateResult:
    """Find duplicate files by grouping candidates by size before hashing."""

    concurrency = validate_concurrency(concurrency)
    root = _validate_root(path)
    files, skipped = _scan_files(root)
    by_size: dict[int, list[Path]] = {}
    total_scanned = 0
    for file_path in files:
        try:
            stat = file_path.stat()
        except OSError:
            skipped += 1
            continue
        total_scanned += 1
        by_size.setdefault(stat.st_size, []).append(file_path)

    candidates = [
        (size_bytes, candidate)
        for size_bytes, group in by_size.items()
        if len(group) >= 2
        for candidate in sorted(group, key=lambda item: str(item))
    ]
    if on_total is not None:
        on_total(len(candidates))

    def _hash_candidate(item: tuple[int, Path]) -> str | None:
        _size_bytes, candidate = item
        try:
            return hash_file(candidate)
        except (OSError, UsageError):
            return None

    outcomes = run_bounded_batch(
        candidates,
        _hash_candidate,
        max_workers=concurrency,
        on_complete=(
            (lambda outcome: on_complete(outcome.item[1])) if on_complete is not None else None
        ),
    )
    digests_by_size: dict[int, dict[str, list[Path]]] = {}
    for outcome in outcomes:
        if outcome.error is not None:
            raise outcome.error
        size_bytes, candidate = outcome.item
        digest = outcome.value
        if digest is None:
            skipped += 1
            continue
        digests_by_size.setdefault(size_bytes, {}).setdefault(digest, []).append(candidate)

    groups: list[DuplicateGroup] = []
    for size_bytes, by_digest in digests_by_size.items():
        for digest, matching in by_digest.items():
            if len(matching) > 1:
                groups.append(
                    DuplicateGroup(
                        size_bytes=size_bytes,
                        sha256=digest,
                        files=sorted(matching, key=lambda item: str(item)),
                    )
                )
    groups.sort(key=lambda group: (-group.size_bytes, str(group.files[0])))
    duplicate_files = sum(len(group.files) - 1 for group in groups)
    reclaimable_bytes = sum(group.size_bytes * (len(group.files) - 1) for group in groups)
    return DuplicateResult(
        root=root,
        groups=groups,
        total_scanned=total_scanned,
        skipped=skipped,
        duplicate_files=duplicate_files,
        reclaimable_bytes=reclaimable_bytes,
        concurrency=concurrency,
    )


def checksum_file(
    path: str | Path,
    *,
    algorithm: str = "sha256",
    on_total: Callable[[int], None] | None = None,
    on_bytes_read: Callable[[int], None] | None = None,
) -> ChecksumResult:
    """Compute a streaming checksum for a single file."""

    file_path = Path(path).expanduser()
    if not file_path.exists():
        raise NotFoundError(f"File does not exist: {file_path}")
    if not file_path.is_file():
        raise UsageError(f"Path is not a file: {file_path}")
    try:
        size_bytes = file_path.stat().st_size
    except OSError as exc:
        raise UsageError(f"Could not stat file {file_path}: {exc}") from exc
    if on_total is not None:
        on_total(size_bytes)
    digest = hash_file(file_path, algorithm=algorithm, on_bytes_read=on_bytes_read)
    return ChecksumResult(
        path=file_path,
        algorithm=algorithm.lower(),
        digest=digest,
        size_bytes=size_bytes,
    )


def largest_to_dict(result: LargestResult) -> dict[str, Any]:
    return {
        "path": str(result.root),
        "limit": result.limit,
        "files": [{"path": str(item.path), "size_bytes": item.size_bytes} for item in result.files],
        "total_scanned": result.total_scanned,
        "total_bytes": result.total_bytes,
        "skipped": result.skipped,
    }


def duplicates_to_dict(result: DuplicateResult) -> dict[str, Any]:
    return {
        "path": str(result.root),
        "concurrency": result.concurrency,
        "groups": [
            {
                "size_bytes": group.size_bytes,
                "sha256": group.sha256,
                "files": [str(path) for path in group.files],
            }
            for group in result.groups
        ],
        "total_scanned": result.total_scanned,
        "skipped": result.skipped,
        "duplicate_groups": len(result.groups),
        "duplicate_files": result.duplicate_files,
        "reclaimable_bytes": result.reclaimable_bytes,
    }
