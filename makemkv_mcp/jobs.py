"""Persistent async job queue backed by aiosqlite."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import aiosqlite

logger = logging.getLogger(__name__)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    drive_index INTEGER NOT NULL,
    title_index INTEGER,
    output_dir TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    progress REAL DEFAULT 0.0,
    progress_message TEXT DEFAULT '',
    created_at REAL NOT NULL,
    started_at REAL,
    completed_at REAL,
    result TEXT,
    error TEXT,
    disc_name TEXT DEFAULT ''
);
"""


class JobStatus(str, Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class JobType(str, Enum):
    rip_title = "rip_title"
    rip_all = "rip_all"
    backup = "backup"


@dataclass
class RipJob:
    id: str
    job_type: JobType
    drive_index: int
    output_dir: str
    status: JobStatus = JobStatus.queued
    title_index: Optional[int] = None
    progress: float = 0.0
    progress_message: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    disc_name: str = ""

    @property
    def duration_seconds(self) -> Optional[float]:
        if self.started_at is None:
            return None
        end = self.completed_at or time.time()
        return end - self.started_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "job_type": self.job_type.value,
            "drive_index": self.drive_index,
            "title_index": self.title_index,
            "output_dir": self.output_dir,
            "status": self.status.value,
            "progress": self.progress,
            "progress_message": self.progress_message,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "result": self.result,
            "error": self.error,
            "disc_name": self.disc_name,
            "duration_seconds": self.duration_seconds,
        }


def _default_db_path() -> Path:
    if sys.platform == "linux":
        base = Path.home() / ".local" / "share" / "makemkv-mcp"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "makemkv-mcp"
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
        base = Path(appdata) / "makemkv-mcp"
    else:
        base = Path.home() / ".local" / "share" / "makemkv-mcp"
    return base / "jobs.db"


class JobQueue:
    """Async job queue with SQLite persistence."""

    def __init__(self, db_path: Optional[str] = None):
        self._db_path = Path(db_path) if db_path else _default_db_path()
        self._db: Optional[aiosqlite.Connection] = None
        self._jobs: dict[str, RipJob] = {}
        self._lock = asyncio.Lock()

    async def initialize(self) -> None:
        """Create DB table and load active jobs into memory."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(str(self._db_path))
        self._db.row_factory = aiosqlite.Row
        await self._db.execute(CREATE_TABLE_SQL)
        await self._db.commit()

        # Load active jobs into memory
        async with self._db.execute(
            "SELECT * FROM jobs WHERE status IN ('queued', 'running')"
        ) as cursor:
            async for row in cursor:
                job = self._row_to_job(row)
                self._jobs[job.id] = job

    async def close(self) -> None:
        """Close the database connection."""
        if self._db:
            await self._db.close()
            self._db = None

    def _row_to_job(self, row: aiosqlite.Row) -> RipJob:
        result = json.loads(row["result"]) if row["result"] else None
        return RipJob(
            id=row["id"],
            job_type=JobType(row["job_type"]),
            drive_index=row["drive_index"],
            title_index=row["title_index"],
            output_dir=row["output_dir"],
            status=JobStatus(row["status"]),
            progress=row["progress"],
            progress_message=row["progress_message"] or "",
            created_at=row["created_at"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            result=result,
            error=row["error"],
            disc_name=row["disc_name"] or "",
        )

    async def create_job(
        self,
        job_type: JobType,
        drive_index: int,
        output_dir: str,
        title_index: Optional[int] = None,
        disc_name: str = "",
    ) -> RipJob:
        """Create a new job and persist it."""
        async with self._lock:
            job = RipJob(
                id=uuid.uuid4().hex[:8],
                job_type=job_type,
                drive_index=drive_index,
                title_index=title_index,
                output_dir=output_dir,
                disc_name=disc_name,
            )
            self._jobs[job.id] = job

            assert self._db is not None
            await self._db.execute(
                """INSERT INTO jobs
                   (id, job_type, drive_index, title_index, output_dir, status,
                    progress, progress_message, created_at, disc_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    job.id,
                    job.job_type.value,
                    job.drive_index,
                    job.title_index,
                    job.output_dir,
                    job.status.value,
                    job.progress,
                    job.progress_message,
                    job.created_at,
                    job.disc_name,
                ),
            )
            await self._db.commit()
            return job

    async def update_job(
        self,
        job_id: str,
        status: Optional[JobStatus] = None,
        progress: Optional[float] = None,
        progress_message: Optional[str] = None,
        result: Optional[dict[str, Any]] = None,
        error: Optional[str] = None,
    ) -> Optional[RipJob]:
        """Update an existing job."""
        async with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                # Try loading from DB
                assert self._db is not None
                async with self._db.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ) as cursor:
                    row = await cursor.fetchone()
                    if not row:
                        return None
                    job = self._row_to_job(row)
                    self._jobs[job.id] = job

            if status is not None:
                job.status = status
                if status == JobStatus.running and job.started_at is None:
                    job.started_at = time.time()
                elif status in (JobStatus.completed, JobStatus.failed, JobStatus.cancelled):
                    job.completed_at = time.time()

            if progress is not None:
                job.progress = progress
            if progress_message is not None:
                job.progress_message = progress_message
            if result is not None:
                job.result = result
            if error is not None:
                job.error = error

            assert self._db is not None
            await self._db.execute(
                """UPDATE jobs SET
                   status=?, progress=?, progress_message=?,
                   started_at=?, completed_at=?, result=?, error=?
                   WHERE id=?""",
                (
                    job.status.value,
                    job.progress,
                    job.progress_message,
                    job.started_at,
                    job.completed_at,
                    json.dumps(job.result) if job.result else None,
                    job.error,
                    job.id,
                ),
            )
            await self._db.commit()

            # Remove from in-memory cache if terminal state
            if job.status in (JobStatus.completed, JobStatus.failed, JobStatus.cancelled):
                self._jobs.pop(job.id, None)

            return job

    async def get_job(self, job_id: str) -> Optional[RipJob]:
        """Get a job by ID. Memory first, then DB."""
        if job_id in self._jobs:
            return self._jobs[job_id]

        assert self._db is not None
        async with self._db.execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return self._row_to_job(row)
        return None

    async def list_jobs(
        self,
        status_filter: Optional[JobStatus] = None,
        limit: int = 20,
    ) -> list[RipJob]:
        """List jobs, optionally filtered by status."""
        assert self._db is not None
        if status_filter:
            query = "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?"
            params = (status_filter.value, limit)
        else:
            query = "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?"
            params = (limit,)

        async with self._db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [self._row_to_job(row) for row in rows]

    async def cancel_job(self, job_id: str) -> Optional[RipJob]:
        """Cancel a queued or running job."""
        return await self.update_job(job_id, status=JobStatus.cancelled)

    async def has_active_job_for_drive(self, drive_index: int) -> bool:
        """Check if there's an active (queued/running) job for a drive."""
        for job in self._jobs.values():
            if (
                job.drive_index == drive_index
                and job.status in (JobStatus.queued, JobStatus.running)
            ):
                return True
        return False
