"""macOS-specific utilities: eject via drutil, device detection via diskutil."""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)


async def eject(drive_index: int) -> bool:
    """Eject disc via `drutil eject`."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "drutil", "eject",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.wait()
        if proc.returncode == 0:
            logger.info("Ejected drive %d via drutil", drive_index)
            return True
        else:
            stderr = b""
            if proc.stderr:
                stderr = await proc.stderr.read()
            logger.warning("Failed to eject via drutil: %s", stderr.decode())
            return False
    except FileNotFoundError:
        logger.error("drutil command not found")
        return False


async def list_optical_devices() -> list[str]:
    """List optical devices via diskutil."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "diskutil", "list",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_data = b""
        if proc.stdout:
            stdout_data = await proc.stdout.read()
        await proc.wait()

        devices = []
        for line in stdout_data.decode().splitlines():
            line = line.strip()
            if "optical" in line.lower() or "cd" in line.lower() or "dvd" in line.lower():
                devices.append(line)
        return devices
    except FileNotFoundError:
        logger.error("diskutil command not found")
        return []
