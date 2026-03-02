"""Windows-specific utilities: eject via PowerShell/WMI, drive detection."""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)


async def eject(drive_index: int) -> bool:
    """Eject disc via PowerShell COM object."""
    # Use PowerShell to eject via Windows Shell COM
    ps_script = (
        "$shell = New-Object -ComObject Shell.Application; "
        "$shell.Namespace(17).Items() | "
        "Where-Object { $_.Type -match 'CD|DVD|Blu' } | "
        f"Select-Object -Index {drive_index} | "
        "ForEach-Object { $_.InvokeVerb('Eject') }"
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            "powershell", "-Command", ps_script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.wait()
        if proc.returncode == 0:
            logger.info("Ejected drive %d via PowerShell", drive_index)
            return True
        else:
            stderr = b""
            if proc.stderr:
                stderr = await proc.stderr.read()
            logger.warning("Failed to eject via PowerShell: %s", stderr.decode())
            return False
    except FileNotFoundError:
        logger.error("powershell command not found")
        return False


async def list_optical_drives() -> list[dict[str, str]]:
    """List optical drives via PowerShell WMI."""
    ps_script = (
        "Get-WmiObject Win32_CDROMDrive | "
        "Select-Object Name, Drive, MediaLoaded | "
        "ConvertTo-Json"
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            "powershell", "-Command", ps_script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_data = b""
        if proc.stdout:
            stdout_data = await proc.stdout.read()
        await proc.wait()

        import json

        data = json.loads(stdout_data.decode())
        if isinstance(data, dict):
            data = [data]
        return data
    except Exception:
        logger.exception("Failed to list optical drives via WMI")
        return []
