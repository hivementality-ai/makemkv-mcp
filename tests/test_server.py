"""Integration tests for MCP server tools (mocked makemkvcon)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from makemkv_mcp.config import AppConfig
from makemkv_mcp.drive_monitor import DriveMonitor
from makemkv_mcp.jobs import JobQueue, JobStatus, JobType
from makemkv_mcp.makemkv import DiscInfo, DriveInfo, MakeMKVRunner, TitleInfo
from makemkv_mcp.notifications import NotificationManager
from makemkv_mcp.server import (
    AppState,
    BackupDiscInput,
    CancelJobInput,
    EjectInput,
    GetConfigInput,
    JobStatusInput,
    ListDrivesInput,
    ListJobsInput,
    MonitorInput,
    ResponseFormat,
    RipAllInput,
    RipTitleInput,
    ScanDiscInput,
    SetConfigInput,
    _get_state,
    makemkv_cancel_job,
    makemkv_eject,
    makemkv_get_config,
    makemkv_job_status,
    makemkv_list_drives,
    makemkv_list_jobs,
    makemkv_monitor,
    makemkv_rip_title,
    makemkv_scan_disc,
    makemkv_set_config,
)


pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def state(tmp_path):
    """Create a full AppState with mocked runner."""
    config = AppConfig()
    runner = MagicMock(spec=MakeMKVRunner)
    job_queue = JobQueue(db_path=str(tmp_path / "test.db"))
    await job_queue.initialize()
    notifier = NotificationManager(config.notifications)
    monitor = DriveMonitor(
        runner=runner,
        job_queue=job_queue,
        notifier=notifier,
        auto_rip_config=config.auto_rip,
        makemkv_config=config.makemkv,
    )

    app_state = AppState(
        config=config,
        runner=runner,
        job_queue=job_queue,
        notifier=notifier,
        monitor=monitor,
    )

    import makemkv_mcp.server as srv
    srv._state = app_state

    yield app_state

    await job_queue.close()
    srv._state = None


def _make_drives():
    return [
        DriveInfo(0, 2, 999, 1, "Test Drive", "TEST_DISC", "/dev/sr0"),
        DriveInfo(1, 0, 999, 0, "", "", ""),
    ]


def _make_disc():
    disc = DiscInfo(attrs={2: "Test Movie", 30: "TEST_MOVIE"})
    disc.titles[0] = TitleInfo(
        index=0,
        attrs={2: "Test Movie", 9: "2:00:00", 10: "30 GB", 11: "30000000000", 27: "title00.mkv"},
    )
    disc.titles[1] = TitleInfo(
        index=1,
        attrs={2: "Extras", 9: "0:15:00", 10: "2 GB", 11: "2000000000", 27: "title01.mkv"},
    )
    return disc


def _mock_ctx():
    ctx = MagicMock()
    ctx.report_progress = AsyncMock()
    return ctx


class TestListDrives:
    async def test_list_drives_markdown(self, state):
        state.runner.list_drives = AsyncMock(return_value=_make_drives())
        result = await makemkv_list_drives(ListDrivesInput())
        assert "Test Drive" in result
        assert "TEST_DISC" in result

    async def test_list_drives_json(self, state):
        state.runner.list_drives = AsyncMock(return_value=_make_drives())
        result = await makemkv_list_drives(
            ListDrivesInput(response_format=ResponseFormat.json)
        )
        data = json.loads(result)
        assert len(data) == 2
        assert data[0]["has_disc"] is True

    async def test_list_drives_empty(self, state):
        state.runner.list_drives = AsyncMock(return_value=[])
        result = await makemkv_list_drives(ListDrivesInput())
        assert "No optical drives" in result


class TestScanDisc:
    async def test_scan_returns_info(self, state):
        state.runner.scan_disc = AsyncMock(return_value=_make_disc())
        ctx = _mock_ctx()
        result = await makemkv_scan_disc(ScanDiscInput(), ctx)
        assert "Test Movie" in result
        assert "2:00:00" in result

    async def test_scan_json(self, state):
        state.runner.scan_disc = AsyncMock(return_value=_make_disc())
        ctx = _mock_ctx()
        result = await makemkv_scan_disc(
            ScanDiscInput(response_format=ResponseFormat.json), ctx
        )
        data = json.loads(result)
        assert data["name"] == "Test Movie"
        assert data["title_count"] == 2


class TestRipTitle:
    async def test_creates_job(self, state):
        state.runner.scan_disc = AsyncMock(return_value=_make_disc())
        state.runner.rip_title = AsyncMock(
            return_value={"success": True, "output_dir": "/tmp", "files": [], "messages": []}
        )

        result = await makemkv_rip_title(
            RipTitleInput(drive_index=0, title_index=0)
        )
        assert "job started" in result.lower() or "Job ID" in result

    async def test_rejects_active_drive(self, state):
        # Create an active job
        await state.job_queue.create_job(
            JobType.rip_title, 0, "/tmp/out", title_index=0
        )

        result = await makemkv_rip_title(
            RipTitleInput(drive_index=0, title_index=0)
        )
        assert "already has an active" in result


class TestJobStatus:
    async def test_returns_status(self, state):
        job = await state.job_queue.create_job(
            JobType.rip_title, 0, "/tmp/out", title_index=0, disc_name="Test"
        )
        result = await makemkv_job_status(JobStatusInput(job_id=job.id))
        assert job.id in result
        assert "queued" in result

    async def test_not_found(self, state):
        result = await makemkv_job_status(JobStatusInput(job_id="nonexistent"))
        assert "not found" in result


class TestListJobs:
    async def test_list_jobs(self, state):
        await state.job_queue.create_job(
            JobType.rip_title, 0, "/tmp/out", title_index=0, disc_name="A"
        )
        await state.job_queue.create_job(
            JobType.rip_all, 0, "/tmp/out2", disc_name="B"
        )
        result = await makemkv_list_jobs(ListJobsInput())
        assert "A" in result
        assert "B" in result

    async def test_list_with_filter(self, state):
        job = await state.job_queue.create_job(
            JobType.rip_title, 0, "/tmp/out", title_index=0, disc_name="A"
        )
        await state.job_queue.update_job(job.id, status=JobStatus.running)
        await state.job_queue.create_job(
            JobType.rip_title, 1, "/tmp/out2", title_index=1, disc_name="B"
        )
        result = await makemkv_list_jobs(
            ListJobsInput(status_filter="running")
        )
        assert "A" in result


class TestCancelJob:
    async def test_cancel_works(self, state):
        job = await state.job_queue.create_job(
            JobType.rip_title, 0, "/tmp/out", title_index=0
        )
        result = await makemkv_cancel_job(CancelJobInput(job_id=job.id))
        assert "cancelled" in result


class TestMonitor:
    async def test_start(self, state):
        result = await makemkv_monitor(MonitorInput(action="start"))
        assert "started" in result

    async def test_stop_when_not_running(self, state):
        result = await makemkv_monitor(MonitorInput(action="stop"))
        assert "not running" in result

    async def test_status(self, state):
        result = await makemkv_monitor(MonitorInput(action="status"))
        assert "stopped" in result or "running" in result


class TestConfig:
    async def test_get_config(self, state):
        result = await makemkv_get_config(GetConfigInput())
        assert "server" in result
        assert "makemkv" in result

    async def test_set_config(self, state):
        result = await makemkv_set_config(
            SetConfigInput(key="auto_rip.enabled", value="true")
        )
        assert "Updated" in result
        assert state.config.auto_rip.enabled is True

    async def test_set_config_invalid_section(self, state):
        result = await makemkv_set_config(
            SetConfigInput(key="nonexistent.field", value="x")
        )
        assert "Unknown" in result

    async def test_set_config_invalid_format(self, state):
        result = await makemkv_set_config(
            SetConfigInput(key="notsection", value="x")
        )
        assert "section.field" in result
