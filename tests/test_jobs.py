"""Tests for the async job queue."""

from __future__ import annotations

import pytest
import pytest_asyncio

from makemkv_mcp.jobs import JobQueue, JobStatus, JobType, RipJob


pytestmark = pytest.mark.asyncio


class TestJobCreation:
    async def test_create_rip_title_job(self, job_queue: JobQueue):
        job = await job_queue.create_job(
            job_type=JobType.rip_title,
            drive_index=0,
            output_dir="/tmp/output",
            title_index=0,
            disc_name="Test Disc",
        )
        assert job.id is not None
        assert len(job.id) == 8
        assert job.job_type == JobType.rip_title
        assert job.drive_index == 0
        assert job.title_index == 0
        assert job.output_dir == "/tmp/output"
        assert job.disc_name == "Test Disc"
        assert job.status == JobStatus.queued

    async def test_create_rip_all_job(self, job_queue: JobQueue):
        job = await job_queue.create_job(
            job_type=JobType.rip_all,
            drive_index=0,
            output_dir="/tmp/output",
            disc_name="Test Disc",
        )
        assert job.title_index is None
        assert job.job_type == JobType.rip_all

    async def test_create_backup_job(self, job_queue: JobQueue):
        job = await job_queue.create_job(
            job_type=JobType.backup,
            drive_index=0,
            output_dir="/tmp/output",
        )
        assert job.job_type == JobType.backup


class TestJobRetrieval:
    async def test_get_job_by_id(self, job_queue: JobQueue):
        created = await job_queue.create_job(
            job_type=JobType.rip_title,
            drive_index=0,
            output_dir="/tmp/output",
            title_index=0,
        )
        fetched = await job_queue.get_job(created.id)
        assert fetched is not None
        assert fetched.id == created.id

    async def test_get_nonexistent_returns_none(self, job_queue: JobQueue):
        result = await job_queue.get_job("nonexistent")
        assert result is None

    async def test_list_all_jobs(self, job_queue: JobQueue):
        await job_queue.create_job(JobType.rip_title, 0, "/tmp/a", title_index=0)
        await job_queue.create_job(JobType.rip_all, 0, "/tmp/b")
        jobs = await job_queue.list_jobs()
        assert len(jobs) == 2

    async def test_list_with_status_filter(self, job_queue: JobQueue):
        job = await job_queue.create_job(JobType.rip_title, 0, "/tmp/a", title_index=0)
        await job_queue.update_job(job.id, status=JobStatus.running)
        await job_queue.create_job(JobType.rip_title, 1, "/tmp/b", title_index=1)

        running = await job_queue.list_jobs(status_filter=JobStatus.running)
        assert len(running) == 1
        assert running[0].id == job.id

    async def test_list_with_limit(self, job_queue: JobQueue):
        for i in range(5):
            await job_queue.create_job(JobType.rip_title, 0, f"/tmp/{i}", title_index=i)
        jobs = await job_queue.list_jobs(limit=3)
        assert len(jobs) == 3


class TestJobUpdates:
    async def test_update_status_to_running(self, job_queue: JobQueue):
        job = await job_queue.create_job(JobType.rip_title, 0, "/tmp/out", title_index=0)
        updated = await job_queue.update_job(job.id, status=JobStatus.running)
        assert updated is not None
        assert updated.status == JobStatus.running
        assert updated.started_at is not None

    async def test_update_progress(self, job_queue: JobQueue):
        job = await job_queue.create_job(JobType.rip_title, 0, "/tmp/out", title_index=0)
        updated = await job_queue.update_job(
            job.id, progress=50.0, progress_message="50%"
        )
        assert updated is not None
        assert updated.progress == 50.0
        assert updated.progress_message == "50%"

    async def test_update_to_completed(self, job_queue: JobQueue):
        job = await job_queue.create_job(JobType.rip_title, 0, "/tmp/out", title_index=0)
        await job_queue.update_job(job.id, status=JobStatus.running)
        result = {"success": True, "files": ["title00.mkv"]}
        updated = await job_queue.update_job(
            job.id, status=JobStatus.completed, result=result
        )
        assert updated is not None
        assert updated.status == JobStatus.completed
        assert updated.completed_at is not None
        assert updated.result == result

    async def test_update_to_failed(self, job_queue: JobQueue):
        job = await job_queue.create_job(JobType.rip_title, 0, "/tmp/out", title_index=0)
        updated = await job_queue.update_job(
            job.id, status=JobStatus.failed, error="Disc read error"
        )
        assert updated is not None
        assert updated.status == JobStatus.failed
        assert updated.error == "Disc read error"

    async def test_update_nonexistent_returns_none(self, job_queue: JobQueue):
        result = await job_queue.update_job("nonexistent", status=JobStatus.running)
        assert result is None


class TestCancellation:
    async def test_cancel_queued_job(self, job_queue: JobQueue):
        job = await job_queue.create_job(JobType.rip_title, 0, "/tmp/out", title_index=0)
        cancelled = await job_queue.cancel_job(job.id)
        assert cancelled is not None
        assert cancelled.status == JobStatus.cancelled

    async def test_cancel_nonexistent_returns_none(self, job_queue: JobQueue):
        result = await job_queue.cancel_job("nonexistent")
        assert result is None


class TestActiveJobCheck:
    async def test_has_active_when_queued(self, job_queue: JobQueue):
        await job_queue.create_job(JobType.rip_title, 0, "/tmp/out", title_index=0)
        assert await job_queue.has_active_job_for_drive(0) is True

    async def test_has_active_when_running(self, job_queue: JobQueue):
        job = await job_queue.create_job(JobType.rip_title, 0, "/tmp/out", title_index=0)
        await job_queue.update_job(job.id, status=JobStatus.running)
        assert await job_queue.has_active_job_for_drive(0) is True

    async def test_no_active_when_empty(self, job_queue: JobQueue):
        assert await job_queue.has_active_job_for_drive(0) is False

    async def test_no_active_after_completed(self, job_queue: JobQueue):
        job = await job_queue.create_job(JobType.rip_title, 0, "/tmp/out", title_index=0)
        await job_queue.update_job(job.id, status=JobStatus.completed)
        assert await job_queue.has_active_job_for_drive(0) is False


class TestJobSerialization:
    async def test_to_dict(self, job_queue: JobQueue):
        job = await job_queue.create_job(
            JobType.rip_title, 0, "/tmp/out", title_index=0, disc_name="Test"
        )
        d = job.to_dict()
        assert d["id"] == job.id
        assert d["job_type"] == "rip_title"
        assert d["status"] == "queued"
        assert d["disc_name"] == "Test"
        assert "duration_seconds" in d
