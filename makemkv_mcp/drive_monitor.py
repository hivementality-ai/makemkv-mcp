"""Background drive polling daemon for automatic disc detection and ripping."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Optional

from makemkv_mcp.config import AutoRipConfig, MakeMKVConfig
from makemkv_mcp.jobs import JobQueue, JobType
from makemkv_mcp.makemkv import DiscInfo, MakeMKVRunner
from makemkv_mcp.notifications import EventType, NotificationManager

logger = logging.getLogger(__name__)


class DriveMonitor:
    """Polls drives for disc insertion and triggers auto-rip."""

    def __init__(
        self,
        runner: MakeMKVRunner,
        job_queue: JobQueue,
        notifier: NotificationManager,
        auto_rip_config: AutoRipConfig,
        makemkv_config: MakeMKVConfig,
    ):
        self._runner = runner
        self._job_queue = job_queue
        self._notifier = notifier
        self._auto_rip_config = auto_rip_config
        self._makemkv_config = makemkv_config
        self._known_discs: dict[int, str] = {}
        self._task: Optional[asyncio.Task[None]] = None

    def start(self) -> None:
        """Start the polling loop."""
        if self._task is not None and not self._task.done():
            logger.warning("Drive monitor already running")
            return
        self._task = asyncio.create_task(self._poll_loop())
        logger.info("Drive monitor started (poll_interval=%ds)", self._auto_rip_config.poll_interval)

    def stop(self) -> None:
        """Stop the polling loop."""
        if self._task and not self._task.done():
            self._task.cancel()
            logger.info("Drive monitor stopped")
        self._task = None

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def _poll_loop(self) -> None:
        """Main polling loop."""
        while True:
            try:
                await self._check_drives()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Error during drive poll")
            await asyncio.sleep(self._auto_rip_config.poll_interval)

    async def _check_drives(self) -> None:
        """List drives, detect new/removed discs."""
        drives = await self._runner.list_drives()

        current_fingerprints: dict[int, str] = {}

        for drive in drives:
            if drive.has_disc:
                fp = hashlib.md5(
                    (drive.drive_name + drive.disc_name).encode()
                ).hexdigest()[:12]
                current_fingerprints[drive.index] = fp

                if drive.index not in self._known_discs or self._known_discs[drive.index] != fp:
                    # New disc detected
                    logger.info(
                        "New disc detected in drive %d: %s",
                        drive.index,
                        drive.disc_name,
                    )
                    disc_info = await self._runner.scan_disc(drive.index)

                    await self._notifier.notify(
                        EventType.disc_detected,
                        {
                            "drive_index": drive.index,
                            "disc_name": drive.disc_name,
                            "title_count": disc_info.title_count,
                        },
                    )

                    if self._auto_rip_config.enabled:
                        await self._auto_rip(drive.index, disc_info)

        # Detect removed discs
        for idx in list(self._known_discs.keys()):
            if idx not in current_fingerprints:
                logger.info("Disc removed from drive %d", idx)

        self._known_discs = current_fingerprints

    async def _auto_rip(self, drive_index: int, disc_info: DiscInfo) -> None:
        """Create a rip job based on the configured strategy."""
        if await self._job_queue.has_active_job_for_drive(drive_index):
            logger.info("Drive %d already has an active job, skipping auto-rip", drive_index)
            return

        from pathlib import Path

        output_base = Path(self._makemkv_config.default_output).expanduser()
        disc_dir = output_base / (disc_info.volume_name or disc_info.name or "unknown")
        output_dir = str(disc_dir)

        strategy = self._auto_rip_config.strategy

        if strategy == "longest":
            longest = disc_info.longest_title
            if longest:
                job = await self._job_queue.create_job(
                    job_type=JobType.rip_title,
                    drive_index=drive_index,
                    output_dir=output_dir,
                    title_index=longest.index,
                    disc_name=disc_info.name,
                )
                logger.info(
                    "Auto-rip (longest): job %s for title %d of %s",
                    job.id,
                    longest.index,
                    disc_info.name,
                )
                asyncio.create_task(
                    self._run_rip_job(job.id, drive_index, longest.index, output_dir)
                )
            else:
                logger.warning("No titles found on disc for auto-rip")

        elif strategy == "all":
            job = await self._job_queue.create_job(
                job_type=JobType.rip_all,
                drive_index=drive_index,
                output_dir=output_dir,
                disc_name=disc_info.name,
            )
            logger.info("Auto-rip (all): job %s for %s", job.id, disc_info.name)
            asyncio.create_task(
                self._run_rip_all_job(job.id, drive_index, output_dir)
            )

        elif strategy == "min_duration":
            titles = disc_info.titles_above_duration(self._makemkv_config.min_title_length)
            if titles:
                for title in titles:
                    job = await self._job_queue.create_job(
                        job_type=JobType.rip_title,
                        drive_index=drive_index,
                        output_dir=output_dir,
                        title_index=title.index,
                        disc_name=disc_info.name,
                    )
                    logger.info(
                        "Auto-rip (min_duration): job %s for title %d of %s",
                        job.id,
                        title.index,
                        disc_info.name,
                    )
                    asyncio.create_task(
                        self._run_rip_job(job.id, drive_index, title.index, output_dir)
                    )
            else:
                logger.warning("No titles above min duration for auto-rip")

    async def _run_rip_job(
        self, job_id: str, drive_index: int, title_index: int, output_dir: str
    ) -> None:
        """Execute a rip job in the background."""
        from makemkv_mcp.jobs import JobStatus

        await self._job_queue.update_job(job_id, status=JobStatus.running)
        job = await self._job_queue.get_job(job_id)
        if job:
            await self._notifier.notify_job_event(EventType.rip_started, job)

        def on_progress(prog):
            asyncio.create_task(
                self._job_queue.update_job(
                    job_id,
                    progress=prog.percentage,
                    progress_message=f"{prog.percentage:.1f}%",
                )
            )

        try:
            result = await self._runner.rip_title(
                drive_index, title_index, output_dir, on_progress=on_progress
            )
            if result["success"]:
                await self._job_queue.update_job(
                    job_id, status=JobStatus.completed, progress=100.0, result=result
                )
                job = await self._job_queue.get_job(job_id)
                if job:
                    await self._notifier.notify_job_event(EventType.rip_completed, job)
                if self._auto_rip_config.eject_after:
                    await self._runner.eject_drive(drive_index)
            else:
                error_msg = "; ".join(result.get("messages", ["Unknown error"]))
                await self._job_queue.update_job(
                    job_id, status=JobStatus.failed, error=error_msg, result=result
                )
                job = await self._job_queue.get_job(job_id)
                if job:
                    await self._notifier.notify_job_event(EventType.rip_failed, job)
        except Exception as e:
            await self._job_queue.update_job(
                job_id, status=JobStatus.failed, error=str(e)
            )
            job = await self._job_queue.get_job(job_id)
            if job:
                await self._notifier.notify_job_event(EventType.rip_failed, job)

    async def _run_rip_all_job(
        self, job_id: str, drive_index: int, output_dir: str
    ) -> None:
        """Execute a rip-all job in the background."""
        from makemkv_mcp.jobs import JobStatus

        await self._job_queue.update_job(job_id, status=JobStatus.running)
        job = await self._job_queue.get_job(job_id)
        if job:
            await self._notifier.notify_job_event(EventType.rip_started, job)

        def on_progress(prog):
            asyncio.create_task(
                self._job_queue.update_job(
                    job_id,
                    progress=prog.percentage,
                    progress_message=f"{prog.percentage:.1f}%",
                )
            )

        try:
            result = await self._runner.rip_all_titles(
                drive_index, output_dir, on_progress=on_progress
            )
            if result["success"]:
                await self._job_queue.update_job(
                    job_id, status=JobStatus.completed, progress=100.0, result=result
                )
                job = await self._job_queue.get_job(job_id)
                if job:
                    await self._notifier.notify_job_event(EventType.rip_completed, job)
                if self._auto_rip_config.eject_after:
                    await self._runner.eject_drive(drive_index)
            else:
                error_msg = "; ".join(result.get("messages", ["Unknown error"]))
                await self._job_queue.update_job(
                    job_id, status=JobStatus.failed, error=error_msg, result=result
                )
                job = await self._job_queue.get_job(job_id)
                if job:
                    await self._notifier.notify_job_event(EventType.rip_failed, job)
        except Exception as e:
            await self._job_queue.update_job(
                job_id, status=JobStatus.failed, error=str(e)
            )
            job = await self._job_queue.get_job(job_id)
            if job:
                await self._notifier.notify_job_event(EventType.rip_failed, job)
