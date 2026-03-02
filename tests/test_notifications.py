"""Tests for the notification system."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

from makemkv_mcp.config import NotificationConfig
from makemkv_mcp.jobs import JobStatus, JobType, RipJob
from makemkv_mcp.notifications import EventType, NotificationManager


pytestmark = pytest.mark.asyncio


@pytest.fixture
def notifier():
    config = NotificationConfig(agent_notify=True)
    return NotificationManager(config)


@pytest.fixture
def sample_job():
    return RipJob(
        id="abc12345",
        job_type=JobType.rip_title,
        drive_index=0,
        output_dir="/tmp/output",
        title_index=0,
        disc_name="Test Disc",
    )


class TestAgentCallback:
    async def test_agent_callback_called(self, notifier):
        callback_data = {}

        def callback(event_type, data):
            callback_data["event"] = event_type
            callback_data["data"] = data

        notifier.register_agent_callback(callback)
        await notifier.notify(EventType.disc_detected, {"disc_name": "Test"})

        assert callback_data["event"] == EventType.disc_detected
        assert callback_data["data"]["disc_name"] == "Test"

    async def test_multiple_callbacks(self, notifier):
        calls = []

        def cb1(event_type, data):
            calls.append(("cb1", event_type))

        def cb2(event_type, data):
            calls.append(("cb2", event_type))

        notifier.register_agent_callback(cb1)
        notifier.register_agent_callback(cb2)
        await notifier.notify(EventType.rip_started, {})

        assert len(calls) == 2

    async def test_failed_callback_doesnt_crash(self, notifier):
        def bad_callback(event_type, data):
            raise RuntimeError("fail")

        notifier.register_agent_callback(bad_callback)
        # Should not raise
        await notifier.notify(EventType.rip_completed, {})


class TestDiscordWebhook:
    async def test_discord_sends_embed(self):
        config = NotificationConfig(
            agent_notify=False,
            discord_webhook="https://discord.com/api/webhooks/test/token",
        )
        notifier = NotificationManager(config)

        with patch("makemkv_mcp.notifications.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_response = AsyncMock()
            mock_response.raise_for_status = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            await notifier.notify(
                EventType.rip_completed,
                {"disc_name": "Test", "id": "abc123", "status": "completed"},
            )

            mock_client.post.assert_called_once()
            call_kwargs = mock_client.post.call_args
            payload = call_kwargs.kwargs.get("json") or call_kwargs[1].get("json")
            assert "embeds" in payload
            embed = payload["embeds"][0]
            assert embed["color"] == 0x2ECC71  # green for completed

    async def test_failed_discord_doesnt_crash(self):
        config = NotificationConfig(
            agent_notify=False,
            discord_webhook="https://discord.com/api/webhooks/test/token",
        )
        notifier = NotificationManager(config)

        with patch("makemkv_mcp.notifications.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(side_effect=Exception("network error"))
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            # Should not raise
            await notifier.notify(EventType.rip_completed, {})


class TestGenericWebhook:
    async def test_webhook_posts_json(self):
        config = NotificationConfig(
            agent_notify=False,
            webhook_url="https://example.com/hook",
        )
        notifier = NotificationManager(config)

        with patch("makemkv_mcp.notifications.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_response = AsyncMock()
            mock_response.raise_for_status = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            await notifier.notify(
                EventType.rip_started,
                {"job_id": "abc123"},
            )

            mock_client.post.assert_called_once()
            call_kwargs = mock_client.post.call_args
            payload = call_kwargs.kwargs.get("json") or call_kwargs[1].get("json")
            assert payload["event"] == EventType.rip_started


class TestEventColors:
    async def test_completed_is_green(self):
        config = NotificationConfig(
            agent_notify=False,
            discord_webhook="https://discord.com/api/webhooks/test/token",
        )
        notifier = NotificationManager(config)

        with patch("makemkv_mcp.notifications.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_response = AsyncMock()
            mock_response.raise_for_status = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            await notifier.notify(EventType.rip_completed, {})
            payload = mock_client.post.call_args.kwargs.get("json") or mock_client.post.call_args[1].get("json")
            assert payload["embeds"][0]["color"] == 0x2ECC71

    async def test_failed_is_red(self):
        config = NotificationConfig(
            agent_notify=False,
            discord_webhook="https://discord.com/api/webhooks/test/token",
        )
        notifier = NotificationManager(config)

        with patch("makemkv_mcp.notifications.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_response = AsyncMock()
            mock_response.raise_for_status = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            await notifier.notify(EventType.rip_failed, {"error": "test"})
            payload = mock_client.post.call_args.kwargs.get("json") or mock_client.post.call_args[1].get("json")
            assert payload["embeds"][0]["color"] == 0xE74C3C


class TestJobNotification:
    async def test_notify_job_event(self, notifier, sample_job):
        callback_data = {}

        def callback(event_type, data):
            callback_data["event"] = event_type
            callback_data["data"] = data

        notifier.register_agent_callback(callback)
        await notifier.notify_job_event(EventType.rip_started, sample_job)

        assert callback_data["event"] == EventType.rip_started
        assert callback_data["data"]["id"] == "abc12345"
        assert callback_data["data"]["disc_name"] == "Test Disc"
