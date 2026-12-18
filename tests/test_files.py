"""Tests for read-only filesystem utilities."""

from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path

import pytest

from heybe.modules.files import service as files_service
from tests.helpers import parse_json


def _write(path: Path, size: int, fill: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((fill * (size // len(fill) + 1))[:size])
    return path


def test_find_largest_orders_and_limits(tmp_path):
    small = _write(tmp_path / "small.txt", 10)
    big = _write(tmp_path / "nested" / "big file.bin", 1000)
    medium = _write(tmp_path / "medium.bin", 100)
    result = files_service.find_largest(tmp_path, limit=2)
    assert [item.path for item in result.files] == [big, medium]
    assert result.files[0].size_bytes == 1000
    assert result.total_scanned == 3
    assert result.total_bytes == 1110
    assert result.skipped == 0
    assert small.exists()

    single_file = files_service.find_largest(big, limit=5)
    assert [item.path for item in single_file.files] == [big]

    duplicate_sizes = [_write(tmp_path / f"same-{i}", 50, bytes([i + 1])) for i in range(3)]
    sorted_same = files_service.find_largest(tmp_path, limit=10)
    same_section = [item.path for item in sorted_same.files if item.size_bytes == 50]
    assert same_section == sorted(duplicate_sizes, key=str)


def test_find_largest_invalid_inputs(tmp_path):
    import pytest

    from heybe.core.errors import NotFoundError, UsageError

    with pytest.raises(NotFoundError):
        files_service.find_largest(tmp_path / "missing")
    with pytest.raises(UsageError):
        files_service.find_largest(tmp_path, limit=0)


def test_find_largest_skips_symlink_loops(tmp_path):
    target = _write(tmp_path / "target.txt", 5)
    (tmp_path / "link").symlink_to(tmp_path)
    result = files_service.find_largest(tmp_path)
    assert [item.path for item in result.files] == [target]


def test_duplicates_groups_by_size_before_hashing(tmp_path, monkeypatch):
    unique_small = _write(tmp_path / "unique-small.bin", 10, b"a")
    unique_large = _write(tmp_path / "unique-large.bin", 900, b"b")
    dup_a = _write(tmp_path / "dup-a.bin", 500, b"same")
    dup_b = _write(tmp_path / "nested" / "dup-b.bin", 500, b"same")
    same_size_a = _write(tmp_path / "same-size-a.bin", 700, b"x")
    same_size_b = _write(tmp_path / "same-size-b.bin", 700, b"y")

    hashed: list[Path] = []
    original_hash = files_service.hash_file

    def tracking_hash(
        path, *, algorithm="sha256", chunk_size=files_service.DEFAULT_CHUNK_SIZE, **kwargs
    ):
        hashed.append(Path(path))
        return original_hash(path, algorithm=algorithm, chunk_size=chunk_size, **kwargs)

    monkeypatch.setattr(files_service, "hash_file", tracking_hash)
    result = files_service.find_duplicates(tmp_path)

    assert len(result.groups) == 1
    group = result.groups[0]
    assert group.size_bytes == 500
    assert group.files == sorted([dup_a, dup_b], key=str)
    assert group.sha256 == hashlib.sha256(b"same" * 125).hexdigest()
    assert result.total_scanned == 6
    assert result.duplicate_files == 1
    assert result.reclaimable_bytes == 500
    assert unique_small not in hashed
    assert unique_large not in hashed
    assert same_size_a in hashed and same_size_b in hashed
    assert dup_a in hashed and dup_b in hashed


def test_duplicates_no_groups_and_empty_files(tmp_path):
    _write(tmp_path / "a", 1, b"a")
    _write(tmp_path / "b", 1, b"b")
    assert files_service.find_duplicates(tmp_path).groups == []

    empty_a = tmp_path / "empty-a"
    empty_b = tmp_path / "empty-b"
    empty_a.write_bytes(b"")
    empty_b.write_bytes(b"")
    result = files_service.find_duplicates(tmp_path)
    assert len(result.groups) == 1
    assert result.groups[0].size_bytes == 0
    assert result.groups[0].files == sorted([empty_a, empty_b], key=str)


def test_hash_and_checksum_report_progress(tmp_path):
    path = tmp_path / "chunked-progress.bin"
    content = b"0123456789abcdef" * 2
    path.write_bytes(content)

    chunks: list[int] = []
    digest = files_service.hash_file(path, chunk_size=7, on_bytes_read=chunks.append)
    assert digest == hashlib.sha256(content).hexdigest()
    assert chunks == [7, 7, 7, 7, 4]

    totals: list[int] = []
    read: list[int] = []
    result = files_service.checksum_file(
        path,
        on_total=totals.append,
        on_bytes_read=read.append,
    )
    assert totals == [len(content)]
    assert read == [len(content)]
    assert result.digest == digest


def test_find_duplicates_bounds_concurrency_and_preserves_groups(tmp_path, monkeypatch):
    for index in range(3):
        size = 40 + index * 10
        _write(tmp_path / f"pair-{index}-a.bin", size, bytes([index + 1]))
        _write(tmp_path / f"pair-{index}-b.bin", size, bytes([index + 1]))

    original_hash = files_service.hash_file
    lock = threading.Lock()
    active = 0
    peak = 0

    def slow_hash(path, **kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            time.sleep(0.04)
            return original_hash(path, **kwargs)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(files_service, "hash_file", slow_hash)
    result = files_service.find_duplicates(tmp_path, concurrency=2)
    assert peak == 2
    assert result.concurrency == 2
    assert len(result.groups) == 3
    assert [group.size_bytes for group in result.groups] == [60, 50, 40]

    with pytest.raises(files_service.UsageError):
        files_service.find_duplicates(tmp_path, concurrency=0)


def test_find_duplicates_reports_progress(tmp_path):
    duplicate_a = _write(tmp_path / "duplicate-a.bin", 40, b"same")
    duplicate_b = _write(tmp_path / "nested" / "duplicate-b.bin", 40, b"same")
    different_a = _write(tmp_path / "different-a.bin", 40, b"aaaa")
    different_b = _write(tmp_path / "different-b.bin", 40, b"bbbb")
    _write(tmp_path / "unique.bin", 15, b"unique")
    (tmp_path / "same-link").symlink_to(tmp_path)

    totals: list[int] = []
    completed: list[Path] = []
    result = files_service.find_duplicates(
        tmp_path,
        on_total=totals.append,
        on_complete=completed.append,
    )
    assert totals == [4]
    assert set(completed) == {duplicate_a, duplicate_b, different_a, different_b}
    assert len(result.groups) == 1
    assert result.groups[0].files == sorted([duplicate_a, duplicate_b], key=str)


def test_hash_file_streams_chunks(tmp_path):
    path = tmp_path / "chunked.bin"
    content = b"0123456789abcdef" * 100
    path.write_bytes(content)
    assert (
        files_service.hash_file(path, algorithm="sha256", chunk_size=7)
        == hashlib.sha256(content).hexdigest()
    )
    result = files_service.checksum_file(path, algorithm="md5")
    assert result.digest == hashlib.md5(content).hexdigest()
    assert result.algorithm == "md5"
    assert result.size_bytes == len(content)


def test_checksum_invalid_inputs(tmp_path):
    import pytest

    from heybe.core.errors import NotFoundError, UsageError

    with pytest.raises(NotFoundError):
        files_service.checksum_file(tmp_path / "missing")
    with pytest.raises(UsageError):
        files_service.checksum_file(tmp_path)
    path = _write(tmp_path / "file", 1)
    with pytest.raises(UsageError):
        files_service.hash_file(path, algorithm="not-a-hash")


def test_files_cli_json_and_human(invoke, tmp_path):
    _write(tmp_path / "a.txt", 40, b"a")
    _write(tmp_path / "nested" / "b.txt", 400, b"b")
    _write(tmp_path / "dup1.txt", 10, b"same")
    _write(tmp_path / "dup2.txt", 10, b"same")

    largest = invoke(["files", "largest", str(tmp_path), "--limit", "2", "--json"])
    assert largest.exit_code == 0
    payload = parse_json(largest)
    assert len(payload["files"]) == 2
    assert payload["files"][0]["path"].endswith("b.txt")

    largest_human = invoke(["files", "largest", str(tmp_path), "--limit", "1"])
    assert "Largest files" in largest_human.stdout

    duplicates = invoke(["files", "duplicates", str(tmp_path), "--json"])
    assert duplicates.exit_code == 0
    dup_payload = parse_json(duplicates)
    assert dup_payload["concurrency"] == 2
    assert dup_payload["duplicate_groups"] == 1
    assert dup_payload["duplicate_files"] == 1
    assert dup_payload["reclaimable_bytes"] == 10

    duplicates_human = invoke(["files", "duplicates", str(tmp_path)])
    assert "Duplicate files" in duplicates_human.stdout

    checksum = invoke(["files", "checksum", str(tmp_path / "a.txt"), "--json"])
    assert checksum.exit_code == 0
    assert parse_json(checksum)["digest"] == hashlib.sha256(b"a" * 40).hexdigest()

    checksum_human = invoke(["files", "checksum", str(tmp_path / "a.txt")])
    assert checksum_human.exit_code == 0
    assert checksum_human.stdout.startswith(hashlib.sha256(b"a" * 40).hexdigest())

    assert invoke(["files", "largest", str(tmp_path / "missing")]).exit_code == 1
    assert (
        invoke(["files", "checksum", str(tmp_path / "a.txt"), "--algorithm", "bogus"]).exit_code
        == 2
    )
    assert invoke(["files", "largest", str(tmp_path), "--limit", "0"]).exit_code == 2
