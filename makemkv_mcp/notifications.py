"""Notification system for rip lifecycle events."""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

import httpx

from makemkv_mcp.config import NotificationConfig
from makemkv_mcp.jobs import RipJob

logger = logging.getLogger(__name__)


class EventType:
    disc_detected = "disc_detected"
    rip_started = "rip_started"
    rip_progress = "rip_progress"
    rip_completed = "rip_completed"
    rip_failed = "rip_failed"
    disc_ejected = "disc_ejected"


# Discord embed colors by event type
DISCORD_COLORS = {
    EventType.disc_detected: 0x3498DB,   # blue
    EventType.rip_started: 0xE67E22,     # orange
    EventType.rip_progress: 0xE67E22,    # orange
    EventType.rip_completed: 0x2ECC71,   # green
    EventType.rip_failed: 0xE74C3C,      # red
    EventType.disc_ejected: 0x9B59B6,    # purple
}

DISCORD_EMOJI = {
    EventType.disc_detected: "\U0001f4bf",   # CD
    EventType.rip_started: "\U0001f504",     # arrows
    EventType.rip_progress: "\U0001f504",    # arrows
    EventType.rip_completed: "\u2705",       # check
    EventType.rip_failed: "\u274c",          # X
    EventType.disc_ejected: "\u23cf\ufe0f",  # eject
}


class NotificationManager:
    """Fan out notifications to all configured channels."""

    def __init__(self, config: NotificationConfig):
        self._config = config
        self._agent_callbacks: list[Callable[[str, dict[str, Any]], None]] = []

    def register_agent_callback(
        self, callback: Callable[[str, dict[str, Any]], None]
    ) -> None:
        self._agent_callbacks.append(callback)

    async def notify(self, event_type: str, data: dict[str, Any]) -> None:
        """Fan out notification to all configured channels."""
        if self._config.agent_notify:
            await self._notify_agent(event_type, data)

        if self._config.discord_webhook:
            await self._notify_discord(event_type, data)

        if self._config.webhook_url:
            await self._notify_webhook(event_type, data)

    async def notify_job_event(self, event_type: str, job: RipJob) -> None:
        """Convenience wrapper for job-related events."""
        await self.notify(event_type, job.to_dict())

    async def _notify_agent(self, event_type: str, data: dict[str, Any]) -> None:
        for callback in self._agent_callbacks:
            try:
                callback(event_type, data)
            except Exception:
                logger.exception("Agent callback failed")

    async def _notify_discord(self, event_type: str, data: dict[str, Any]) -> None:
        assert self._config.discord_webhook is not None

        color = DISCORD_COLORS.get(event_type, 0x95A5A6)
        emoji = DISCORD_EMOJI.get(event_type, "")
        title = f"{emoji} {event_type.replace('_', ' ').title()}"

        fields = []
        if data.get("disc_name"):
            fields.append({"name": "Disc", "value": data["disc_name"], "inline": True})
        if data.get("id"):
            fields.append({"name": "Job ID", "value": data["id"], "inline": True})
        if data.get("status"):
            fields.append({"name": "Status", "value": data["status"], "inline": True})
        if data.get("progress") is not None and event_type == EventType.rip_progress:
            fields.append(
                {"name": "Progress", "value": f"{data['progress']:.1f}%", "inline": True}
            )
        if data.get("duration_seconds") is not None and event_type == EventType.rip_completed:
            mins = data["duration_seconds"] / 60
            fields.append(
                {"name": "Duration", "value": f"{mins:.1f} minutes", "inline": True}
            )
        if data.get("error") and event_type == EventType.rip_failed:
            fields.append({"name": "Error", "value": data["error"], "inline": False})

        embed = {
            "title": title,
            "color": color,
            "fields": fields,
        }

        payload = {"embeds": [embed]}

        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    self._config.discord_webhook,
                    json=payload,
                    timeout=10.0,
                )
                resp.raise_for_status()
        except Exception:
            logger.exception("Discord webhook notification failed")

    async def _notify_webhook(self, event_type: str, data: dict[str, Any]) -> None:
        assert self._config.webhook_url is not None

        payload = {
            "event": event_type,
            "data": data,
        }

        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    self._config.webhook_url,
                    json=payload,
                    timeout=10.0,
                )
                resp.raise_for_status()
        except Exception:
            logger.exception("Generic webhook notification failed")
