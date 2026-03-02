"""Linux-specific utilities: eject, device paths."""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)


def device_path(drive_index: int) -> str:
    """Return device path for a given drive index."""
    return f"/dev/sr{drive_index}"


async def eject(drive_index: int) -> bool:
    """Eject disc via `eject /dev/srN`."""
    dev = device_path(drive_index)
    try:
        proc = await asyncio.create_subprocess_exec(
            "eject", dev,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.wait()
        if proc.returncode == 0:
            logger.info("Ejected %s", dev)
            return True
        else:
            stderr = b""
            if proc.stderr:
                stderr = await proc.stderr.read()
            logger.warning("Failed to eject %s: %s", dev, stderr.decode())
            return False
    except FileNotFoundError:
        logger.error("eject command not found")
        return False


UDEV_RULE_TEMPLATE = """\
# MakeMKV MCP auto-detect rule
# Place in /etc/udev/rules.d/99-makemkv-mcp.rules
ACTION=="change", SUBSYSTEM=="block", KERNEL=="sr[0-9]*", ENV{ID_CDROM_MEDIA}=="1", \\
    RUN+="/usr/bin/systemctl restart makemkv-mcp.service"
"""
