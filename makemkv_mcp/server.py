"""MCP server entry point with all tools and lifespan management."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel, ConfigDict, Field

from makemkv_mcp.config import AppConfig, load_config, save_default_config
from makemkv_mcp.drive_monitor import DriveMonitor
from makemkv_mcp.jobs import JobQueue, JobStatus, JobType, RipJob
from makemkv_mcp.makemkv import MakeMKVRunner
from makemkv_mcp.notifications import EventType, NotificationManager

logger = logging.getLogger(__name__)


# --- State ---


class AppState:
    """Container for all server-wide state."""

    def __init__(
        self,
        config: AppConfig,
        runner: MakeMKVRunner,
        job_queue: JobQueue,
        notifier: NotificationManager,
        monitor: DriveMonitor,
    ):
        self.config = config
        self.runner = runner
        self.job_queue = job_queue
        self.notifier = notifier
        self.monitor = monitor


# Global state reference set during lifespan
_state: Optional[AppState] = None


def _get_state() -> AppState:
    assert _state is not None, "Server not initialized"
    return _state


# --- Lifespan ---


@asynccontextmanager
async def lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    """Manage server lifecycle: init resources on startup, cleanup on shutdown."""
    global _state

    config = getattr(server, "_makemkv_config", None) or load_config()

    runner = MakeMKVRunner(
        binary=config.makemkv.binary,
        timeout=config.makemkv.timeout,
    )

    job_queue = JobQueue()
    await job_queue.initialize()

    notifier = NotificationManager(config.notifications)

    monitor = DriveMonitor(
        runner=runner,
        job_queue=job_queue,
        notifier=notifier,
        auto_rip_config=config.auto_rip,
        makemkv_config=config.makemkv,
    )

    if config.auto_rip.enabled:
        monitor.start()

    _state = AppState(
        config=config,
        runner=runner,
        job_queue=job_queue,
        notifier=notifier,
        monitor=monitor,
    )

    try:
        yield {}
    finally:
        monitor.stop()
        await job_queue.close()
        _state = None


# --- MCP Server ---

mcp = FastMCP(
    "makemkv-mcp",
    instructions="MCP server for MakeMKV disc ripping",
    lifespan=lifespan,
)


# --- Input Models ---


class ResponseFormat(str, Enum):
    markdown = "markdown"
    json = "json"


class ListDrivesInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    response_format: ResponseFormat = Field(
        default=ResponseFormat.markdown,
        description="Response format: markdown or json",
    )


class ScanDiscInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    drive_index: int = Field(default=0, ge=0, description="Drive index to scan")
    response_format: ResponseFormat = Field(
        default=ResponseFormat.markdown,
        description="Response format: markdown or json",
    )


class RipTitleInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    drive_index: int = Field(default=0, ge=0, description="Drive index")
    title_index: int = Field(ge=0, description="Title index to rip")
    output_dir: Optional[str] = Field(
        default=None, description="Output directory (default from config)"
    )


class RipAllInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    drive_index: int = Field(default=0, ge=0, description="Drive index")
    output_dir: Optional[str] = Field(
        default=None, description="Output directory (default from config)"
    )
    min_duration: Optional[int] = Field(
        default=None,
        ge=0,
        description="Minimum title duration in seconds (optional filter)",
    )


class BackupDiscInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    drive_index: int = Field(default=0, ge=0, description="Drive index")
    output_dir: Optional[str] = Field(
        default=None, description="Output directory (default from config)"
    )


class JobStatusInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    job_id: str = Field(description="Job ID to check")


class ListJobsInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    status_filter: Optional[str] = Field(
        default=None,
        description="Filter by status: queued, running, completed, failed, cancelled",
    )
    limit: int = Field(default=20, ge=1, le=100, description="Max jobs to return")


class CancelJobInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    job_id: str = Field(description="Job ID to cancel")


class EjectInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    drive_index: int = Field(default=0, ge=0, description="Drive index to eject")


class MonitorInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: Literal["start", "stop", "status"] = Field(
        description="Monitor action: start, stop, or status"
    )


class GetConfigInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class SetConfigInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    key: str = Field(
        description="Dot-separated config key (e.g., 'auto_rip.enabled')"
    )
    value: str = Field(description="New value (will be type-coerced)")


# --- Tool Implementations ---


@mcp.tool(
    annotations={"readOnlyHint": True, "idempotentHint": True},
)
async def makemkv_list_drives(input: ListDrivesInput) -> str:
    """List optical drives and their disc status."""
    state = _get_state()
    drives = await state.runner.list_drives()

    if input.response_format == ResponseFormat.json:
        return json.dumps([d.to_dict() for d in drives], indent=2)

    if not drives:
        return "No optical drives detected."

    lines = ["| # | Drive | Disc | Device |", "|---|-------|------|--------|"]
    for d in drives:
        icon = "\U0001f4bf" if d.has_disc else "\u26aa"
        disc = d.disc_name if d.has_disc else "(empty)"
        lines.append(f"| {d.index} | {d.drive_name} | {icon} {disc} | {d.device} |")

    return "\n".join(lines)


@mcp.tool(
    annotations={"readOnlyHint": True, "idempotentHint": True},
)
async def makemkv_scan_disc(input: ScanDiscInput, ctx: Context) -> str:
    """Scan a disc for titles, streams, durations, and sizes."""
    state = _get_state()

    await ctx.report_progress(0, 1)
    disc = await state.runner.scan_disc(input.drive_index)
    await ctx.report_progress(1, 1)

    if input.response_format == ResponseFormat.json:
        return json.dumps(disc.to_dict(), indent=2)

    lines = [f"## {disc.name}"]
    if disc.volume_name:
        lines.append(f"Volume: `{disc.volume_name}`")
    lines.append(f"Titles: {disc.title_count}")
    lines.append("")

    longest = disc.longest_title

    for idx, title in sorted(disc.titles.items()):
        marker = " \u2b50" if longest and title.index == longest.index else ""
        lines.append(
            f"**Title {idx}**: {title.name} — {title.duration} — "
            f"{title.size_human}"
            + (f" — {title.chapters} chapters" if title.chapters else "")
            + marker
        )

        for sidx, stream in sorted(title.streams.items()):
            lines.append(f"  - Stream {sidx}: {stream.description}")

        lines.append("")

    if longest:
        lines.append(
            f"\U0001f4a1 Longest title: Title {longest.index} "
            f"({longest.duration}, {longest.size_human})"
        )

    return "\n".join(lines)


async def _run_rip_task(
    job_id: str,
    runner: MakeMKVRunner,
    job_queue: JobQueue,
    notifier: NotificationManager,
    drive_index: int,
    title_index: Optional[int],
    output_dir: str,
    rip_type: str,
    eject_after: bool,
) -> None:
    """Background task for rip operations."""
    await job_queue.update_job(job_id, status=JobStatus.running)
    job = await job_queue.get_job(job_id)
    if job:
        await notifier.notify_job_event(EventType.rip_started, job)

    def on_progress(prog):
        asyncio.create_task(
            job_queue.update_job(
                job_id,
                progress=prog.percentage,
                progress_message=f"{prog.percentage:.1f}%",
            )
        )

    try:
        if rip_type == "title":
            assert title_index is not None
            result = await runner.rip_title(
                drive_index, title_index, output_dir, on_progress=on_progress
            )
        elif rip_type == "all":
            result = await runner.rip_all_titles(
                drive_index, output_dir, on_progress=on_progress
            )
        elif rip_type == "backup":
            result = await runner.backup_disc(
                drive_index, output_dir, on_progress=on_progress
            )
        else:
            raise ValueError(f"Unknown rip type: {rip_type}")

        if result["success"]:
            await job_queue.update_job(
                job_id, status=JobStatus.completed, progress=100.0, result=result
            )
            job = await job_queue.get_job(job_id)
            if job:
                await notifier.notify_job_event(EventType.rip_completed, job)
            if eject_after:
                await runner.eject_drive(drive_index)
                await notifier.notify(
                    EventType.disc_ejected, {"drive_index": drive_index}
                )
        else:
            error_msg = "; ".join(result.get("messages", ["Unknown error"]))
            await job_queue.update_job(
                job_id, status=JobStatus.failed, error=error_msg, result=result
            )
            job = await job_queue.get_job(job_id)
            if job:
                await notifier.notify_job_event(EventType.rip_failed, job)

    except Exception as e:
        logger.exception("Rip job %s failed", job_id)
        await job_queue.update_job(job_id, status=JobStatus.failed, error=str(e))
        job = await job_queue.get_job(job_id)
        if job:
            await notifier.notify_job_event(EventType.rip_failed, job)


@mcp.tool()
async def makemkv_rip_title(input: RipTitleInput) -> str:
    """Start ripping a single title from disc. Returns immediately with a job ID."""
    state = _get_state()

    if await state.job_queue.has_active_job_for_drive(input.drive_index):
        return (
            "Drive {} already has an active rip job. "
            "Wait for it to complete or cancel it first."
        ).format(input.drive_index)

    # Quick scan for disc name
    disc = await state.runner.scan_disc(input.drive_index)
    output_dir = input.output_dir or str(
        Path(state.config.makemkv.default_output).expanduser()
        / (disc.volume_name or disc.name or "unknown")
    )

    job = await state.job_queue.create_job(
        job_type=JobType.rip_title,
        drive_index=input.drive_index,
        output_dir=output_dir,
        title_index=input.title_index,
        disc_name=disc.name,
    )

    asyncio.create_task(
        _run_rip_task(
            job.id,
            state.runner,
            state.job_queue,
            state.notifier,
            input.drive_index,
            input.title_index,
            output_dir,
            "title",
            state.config.auto_rip.eject_after,
        )
    )

    return (
        f"\U0001f504 Rip job started!\n"
        f"Job ID: `{job.id}`\n"
        f"Disc: {disc.name}\n"
        f"Title: {input.title_index}\n"
        f"Output: `{output_dir}`"
    )


@mcp.tool()
async def makemkv_rip_all(input: RipAllInput) -> str:
    """Start ripping all titles from disc. Returns immediately with a job ID."""
    state = _get_state()

    if await state.job_queue.has_active_job_for_drive(input.drive_index):
        return (
            "Drive {} already has an active rip job. "
            "Wait for it to complete or cancel it first."
        ).format(input.drive_index)

    disc = await state.runner.scan_disc(input.drive_index)
    output_dir = input.output_dir or str(
        Path(state.config.makemkv.default_output).expanduser()
        / (disc.volume_name or disc.name or "unknown")
    )

    job = await state.job_queue.create_job(
        job_type=JobType.rip_all,
        drive_index=input.drive_index,
        output_dir=output_dir,
        disc_name=disc.name,
    )

    asyncio.create_task(
        _run_rip_task(
            job.id,
            state.runner,
            state.job_queue,
            state.notifier,
            input.drive_index,
            None,
            output_dir,
            "all",
            state.config.auto_rip.eject_after,
        )
    )

    title_count = disc.title_count
    if input.min_duration:
        filtered = disc.titles_above_duration(input.min_duration)
        title_count = len(filtered)

    return (
        f"\U0001f504 Rip-all job started!\n"
        f"Job ID: `{job.id}`\n"
        f"Disc: {disc.name}\n"
        f"Titles: {title_count}\n"
        f"Output: `{output_dir}`"
    )


@mcp.tool()
async def makemkv_backup_disc(input: BackupDiscInput) -> str:
    """Full disc backup. Returns immediately with a job ID."""
    state = _get_state()

    if await state.job_queue.has_active_job_for_drive(input.drive_index):
        return (
            "Drive {} already has an active rip job. "
            "Wait for it to complete or cancel it first."
        ).format(input.drive_index)

    disc = await state.runner.scan_disc(input.drive_index)
    output_dir = input.output_dir or str(
        Path(state.config.makemkv.default_output).expanduser()
        / (disc.volume_name or disc.name or "unknown")
    )

    job = await state.job_queue.create_job(
        job_type=JobType.backup,
        drive_index=input.drive_index,
        output_dir=output_dir,
        disc_name=disc.name,
    )

    asyncio.create_task(
        _run_rip_task(
            job.id,
            state.runner,
            state.job_queue,
            state.notifier,
            input.drive_index,
            None,
            output_dir,
            "backup",
            state.config.auto_rip.eject_after,
        )
    )

    return (
        f"\U0001f504 Backup job started!\n"
        f"Job ID: `{job.id}`\n"
        f"Disc: {disc.name}\n"
        f"Output: `{output_dir}`"
    )


@mcp.tool(
    annotations={"readOnlyHint": True, "idempotentHint": True},
)
async def makemkv_job_status(input: JobStatusInput) -> str:
    """Check the status and progress of a rip job."""
    state = _get_state()
    job = await state.job_queue.get_job(input.job_id)

    if not job:
        return f"Job `{input.job_id}` not found."

    status_icons = {
        "queued": "\u23f3",
        "running": "\U0001f504",
        "completed": "\u2705",
        "failed": "\u274c",
        "cancelled": "\U0001f6ab",
    }

    icon = status_icons.get(job.status.value, "")
    lines = [
        f"Job `{job.id}` {icon}",
        f"Status: {job.status.value}",
        f"Type: {job.job_type.value}",
        f"Disc: {job.disc_name}",
    ]

    if job.title_index is not None:
        lines.append(f"Title: {job.title_index}")

    if job.status == JobStatus.running:
        lines.append(f"Progress: {job.progress:.1f}%")
        if job.progress_message:
            lines.append(f"Message: {job.progress_message}")

    if job.duration_seconds is not None:
        mins = job.duration_seconds / 60
        lines.append(f"Duration: {mins:.1f} minutes")

    if job.result:
        lines.append(f"Output: `{job.result.get('output_dir', '')}`")
        files = job.result.get("files", [])
        if files:
            lines.append(f"Files: {len(files)}")

    if job.error:
        lines.append(f"Error: {job.error}")

    return "\n".join(lines)


@mcp.tool(
    annotations={"readOnlyHint": True, "idempotentHint": True},
)
async def makemkv_list_jobs(input: ListJobsInput) -> str:
    """List recent rip jobs with optional status filter."""
    state = _get_state()

    status_filter = None
    if input.status_filter:
        try:
            status_filter = JobStatus(input.status_filter)
        except ValueError:
            return f"Invalid status filter: {input.status_filter}"

    jobs = await state.job_queue.list_jobs(
        status_filter=status_filter, limit=input.limit
    )

    if not jobs:
        return "No jobs found."

    lines = [
        "| ID | Type | Disc | Status | Progress |",
        "|----|------|------|--------|----------|",
    ]
    for j in jobs:
        progress = f"{j.progress:.0f}%" if j.status == JobStatus.running else ""
        lines.append(
            f"| `{j.id}` | {j.job_type.value} | {j.disc_name} | {j.status.value} | {progress} |"
        )

    return "\n".join(lines)


@mcp.tool(
    annotations={"destructiveHint": True},
)
async def makemkv_cancel_job(input: CancelJobInput) -> str:
    """Cancel a queued or running rip job."""
    state = _get_state()
    job = await state.job_queue.cancel_job(input.job_id)

    if not job:
        return f"Job `{input.job_id}` not found."

    return f"Job `{job.id}` cancelled."


@mcp.tool()
async def makemkv_eject(input: EjectInput) -> str:
    """Eject disc from the specified drive."""
    state = _get_state()
    success = await state.runner.eject_drive(input.drive_index)

    if success:
        await state.notifier.notify(
            EventType.disc_ejected, {"drive_index": input.drive_index}
        )
        return f"Drive {input.drive_index} ejected."
    else:
        return f"Failed to eject drive {input.drive_index}."


@mcp.tool()
async def makemkv_monitor(input: MonitorInput) -> str:
    """Start, stop, or check the status of the drive auto-rip monitor."""
    state = _get_state()

    if input.action == "start":
        if state.monitor.is_running:
            return "Drive monitor is already running."
        state.monitor.start()
        return "Drive monitor started."

    elif input.action == "stop":
        if not state.monitor.is_running:
            return "Drive monitor is not running."
        state.monitor.stop()
        return "Drive monitor stopped."

    else:  # status
        running = state.monitor.is_running
        status = "running" if running else "stopped"
        return (
            f"Drive monitor: {status}\n"
            f"Auto-rip: {'enabled' if state.config.auto_rip.enabled else 'disabled'}\n"
            f"Strategy: {state.config.auto_rip.strategy}\n"
            f"Poll interval: {state.config.auto_rip.poll_interval}s"
        )


@mcp.tool(
    annotations={"readOnlyHint": True},
)
async def makemkv_get_config(input: GetConfigInput) -> str:
    """Get current server configuration as YAML."""
    state = _get_state()
    data = state.config.model_dump()
    return yaml.dump(data, default_flow_style=False, sort_keys=False)


@mcp.tool()
async def makemkv_set_config(input: SetConfigInput) -> str:
    """Update a config value at runtime (not persisted to disk)."""
    state = _get_state()

    parts = input.key.split(".")
    if len(parts) != 2:
        return "Key must be in 'section.field' format (e.g., 'auto_rip.enabled')"

    section_name, field_name = parts

    config_dict = state.config.model_dump()
    if section_name not in config_dict:
        return f"Unknown config section: {section_name}"
    if field_name not in config_dict[section_name]:
        return f"Unknown config field: {section_name}.{field_name}"

    # Type-coerce value
    current = config_dict[section_name][field_name]
    try:
        if isinstance(current, bool):
            coerced = input.value.lower() in ("true", "1", "yes")
        elif isinstance(current, int):
            coerced = int(input.value)
        elif isinstance(current, float):
            coerced = float(input.value)
        elif current is None:
            coerced = input.value if input.value.lower() != "null" else None
        else:
            coerced = input.value
    except (ValueError, TypeError) as e:
        return f"Cannot coerce '{input.value}' to {type(current).__name__}: {e}"

    config_dict[section_name][field_name] = coerced
    state.config = AppConfig(**config_dict)

    return f"Updated `{input.key}` = `{coerced}`"


# --- CLI entry point ---


def main() -> None:
    """CLI entry point for makemkv-mcp server."""
    parser = argparse.ArgumentParser(
        prog="makemkv-mcp",
        description="MakeMKV MCP Server",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable_http"],
        default=None,
        help="MCP transport type",
    )
    parser.add_argument("--port", type=int, default=None, help="Server port")
    parser.add_argument("--host", type=str, default=None, help="Server bind address")
    parser.add_argument("--config", type=str, default=None, help="Config file path")
    parser.add_argument(
        "--init-config",
        action="store_true",
        help="Write default config and exit",
    )

    args = parser.parse_args()

    if args.init_config:
        path = save_default_config(args.config)
        print(f"Default config written to: {path}")
        return

    # Configure logging to stderr (important for stdio transport)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        stream=sys.stderr,
    )

    config = load_config(args.config)

    # CLI overrides
    transport = args.transport or config.server.transport
    host = args.host or config.server.host
    port = args.port or config.server.port

    # Attach config to server for lifespan to pick up
    mcp._makemkv_config = config  # type: ignore[attr-defined]

    if transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="streamable-http", host=host, port=port)


if __name__ == "__main__":
    main()
