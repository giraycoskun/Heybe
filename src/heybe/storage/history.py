"""SQLite execution history for scheduled jobs."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from heybe.core.clock import to_utc_iso, utc_now


@dataclass(frozen=True)
class ExecutionRecord:
    id: str
    job_name: str
    started_at: str
    ended_at: str | None
    duration_seconds: float | None
    exit_code: int | None
    status: str
    error: str | None
    log_file: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_id": self.id,
            "job_name": self.job_name,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_seconds": self.duration_seconds,
            "exit_code": self.exit_code,
            "status": self.status,
            "error": self.error,
            "log_file": self.log_file,
        }


class HistoryStore:
    """Small SQLite-backed store with UTC timestamps and bounded retention."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path, timeout=10.0)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_executions (
                    id TEXT PRIMARY KEY,
                    job_name TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    duration_seconds REAL,
                    exit_code INTEGER,
                    status TEXT NOT NULL,
                    error TEXT,
                    log_file TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_job_executions_job_started
                ON job_executions (job_name, started_at DESC)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_job_executions_started
                ON job_executions (started_at DESC)
                """
            )
            connection.commit()
            yield connection
        finally:
            connection.close()

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ExecutionRecord:
        return ExecutionRecord(
            id=str(row["id"]),
            job_name=str(row["job_name"]),
            started_at=str(row["started_at"]),
            ended_at=row["ended_at"],
            duration_seconds=row["duration_seconds"],
            exit_code=row["exit_code"],
            status=str(row["status"]),
            error=row["error"],
            log_file=row["log_file"],
        )

    def add(self, record: ExecutionRecord) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO job_executions (
                    id, job_name, started_at, ended_at, duration_seconds,
                    exit_code, status, error, log_file
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.job_name,
                    record.started_at,
                    record.ended_at,
                    record.duration_seconds,
                    record.exit_code,
                    record.status,
                    record.error,
                    record.log_file,
                ),
            )
            connection.commit()

    def list_records(
        self, *, limit: int = 20, job_name: str | None = None
    ) -> list[ExecutionRecord]:
        with self._connect() as connection:
            if job_name is None:
                rows = connection.execute(
                    """
                    SELECT * FROM job_executions
                    ORDER BY started_at DESC, id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT * FROM job_executions
                    WHERE job_name = ?
                    ORDER BY started_at DESC, id DESC
                    LIMIT ?
                    """,
                    (job_name, limit),
                ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def get(self, execution_id: str, *, job_name: str | None = None) -> ExecutionRecord | None:
        with self._connect() as connection:
            if job_name is None:
                row = connection.execute(
                    "SELECT * FROM job_executions WHERE id = ?",
                    (execution_id,),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM job_executions WHERE id = ? AND job_name = ?",
                    (execution_id, job_name),
                ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def latest_for_job(self, job_name: str) -> ExecutionRecord | None:
        records = self.list_records(limit=1, job_name=job_name)
        return records[0] if records else None

    def prune(self, *, retention_days: int, max_entries: int) -> list[str]:
        """Delete expired and excess rows, returning removed log references."""

        cutoff = to_utc_iso(utc_now() - timedelta(days=retention_days))
        with self._connect() as connection:
            old_rows = connection.execute(
                "SELECT id FROM job_executions WHERE started_at < ?",
                (cutoff,),
            ).fetchall()
            old_ids = {str(row["id"]) for row in old_rows}
            keep_rows = connection.execute(
                """
                SELECT id FROM job_executions
                ORDER BY started_at DESC, id DESC
                LIMIT ?
                """,
                (max_entries,),
            ).fetchall()
            keep_ids = {str(row["id"]) for row in keep_rows}
            all_rows = connection.execute("SELECT id, log_file FROM job_executions").fetchall()
            delete_ids = [
                str(row["id"])
                for row in all_rows
                if str(row["id"]) in old_ids or str(row["id"]) not in keep_ids
            ]
            delete_set = set(delete_ids)
            removed_logs = sorted(
                {
                    str(row["log_file"])
                    for row in all_rows
                    if str(row["id"]) in delete_set and row["log_file"]
                }
            )
            if delete_ids:
                placeholders = ",".join("?" for _ in delete_ids)
                connection.execute(
                    f"DELETE FROM job_executions WHERE id IN ({placeholders})",
                    delete_ids,
                )
                connection.commit()
            return removed_logs

    def count(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM job_executions").fetchone()
        return int(row["count"]) if row is not None else 0
