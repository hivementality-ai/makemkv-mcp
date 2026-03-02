"""Shared test fixtures."""

from __future__ import annotations

import pytest
import pytest_asyncio

from makemkv_mcp.jobs import JobQueue


SAMPLE_DRIVE_OUTPUT = [
    'DRV:0,2,999,1,"BD-RE ASUS BW-16D1HT 3.10","BLADE_RUNNER_2049","/dev/sr0"',
    'DRV:1,0,999,0,"","",""',
    'DRV:2,0,999,0,"","",""',
]

SAMPLE_DISC_INFO_OUTPUT = [
    'CINFO:1,6209,"Blu-ray disc"',
    'CINFO:2,0,"Blade Runner 2049"',
    'CINFO:30,0,"BLADE_RUNNER_2049"',
    'TCOUNT:3',
    'TINFO:0,2,0,"Blade Runner 2049"',
    'TINFO:0,8,0,"33"',
    'TINFO:0,9,0,"2:43:24"',
    'TINFO:0,10,0,"45.2 GB"',
    'TINFO:0,11,0,"48556478464"',
    'TINFO:0,27,0,"title00.mkv"',
    'SINFO:0,0,1,6209,"Video"',
    'SINFO:0,0,5,0,"V_MPEG4/ISO/AVC"',
    'SINFO:0,0,6,0,"Mpeg4 AVC High@L4.1"',
    'SINFO:0,0,19,0,"1920x1080"',
    'SINFO:0,0,20,0,"16:9"',
    'SINFO:0,1,1,6209,"Audio"',
    'SINFO:0,1,3,0,"eng"',
    'SINFO:0,1,4,0,"English"',
    'SINFO:0,1,6,0,"DTS-HD MA"',
    'SINFO:0,1,7,0,"DTS-HD Master Audio"',
    'SINFO:0,1,24,0,"8"',
    'SINFO:0,2,1,6209,"Subtitle"',
    'SINFO:0,2,3,0,"eng"',
    'SINFO:0,2,4,0,"English"',
    'SINFO:0,2,6,0,"PGS"',
    'TINFO:1,2,0,"Behind the Scenes"',
    'TINFO:1,9,0,"0:22:15"',
    'TINFO:1,10,0,"2.1 GB"',
    'TINFO:1,11,0,"2253619200"',
    'TINFO:1,27,0,"title01.mkv"',
    'TINFO:2,2,0,"Trailer"',
    'TINFO:2,9,0,"0:02:30"',
    'TINFO:2,10,0,"350 MB"',
    'TINFO:2,11,0,"367001600"',
    'TINFO:2,27,0,"title02.mkv"',
]


@pytest.fixture
def sample_drive_output() -> list[str]:
    return SAMPLE_DRIVE_OUTPUT[:]


@pytest.fixture
def sample_disc_output() -> list[str]:
    return SAMPLE_DISC_INFO_OUTPUT[:]


@pytest_asyncio.fixture
async def job_queue(tmp_path):
    db_path = str(tmp_path / "test_jobs.db")
    queue = JobQueue(db_path=db_path)
    await queue.initialize()
    yield queue
    await queue.close()
