"""Tests for configuration loading and saving."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from makemkv_mcp.config import AppConfig, load_config, save_default_config


class TestDefaultConfig:
    def test_default_values(self):
        config = AppConfig()
        assert config.server.host == "0.0.0.0"
        assert config.server.port == 8099
        assert config.server.transport == "stdio"
        assert config.makemkv.binary == "makemkvcon"
        assert config.makemkv.default_output == "~/makemkv-output"
        assert config.makemkv.min_title_length == 120
        assert config.makemkv.timeout == 7200
        assert config.auto_rip.enabled is False
        assert config.auto_rip.poll_interval == 30
        assert config.auto_rip.strategy == "longest"
        assert config.auto_rip.eject_after is True
        assert config.notifications.agent_notify is True
        assert config.notifications.discord_webhook is None
        assert config.notifications.webhook_url is None


class TestLoadConfig:
    def test_load_defaults_when_no_file(self, tmp_path):
        config = load_config(str(tmp_path / "nonexistent.yaml"))
        assert config.server.port == 8099

    def test_load_from_yaml(self, tmp_path):
        config_data = {
            "server": {"port": 9999, "transport": "streamable_http"},
            "makemkv": {"binary": "/usr/local/bin/makemkvcon"},
            "auto_rip": {"enabled": True, "strategy": "all"},
        }
        config_file = tmp_path / "config.yaml"
        config_file.write_text(yaml.dump(config_data))

        config = load_config(str(config_file))
        assert config.server.port == 9999
        assert config.server.transport == "streamable_http"
        assert config.makemkv.binary == "/usr/local/bin/makemkvcon"
        assert config.auto_rip.enabled is True
        assert config.auto_rip.strategy == "all"
        # Defaults should still be present for unspecified fields
        assert config.makemkv.timeout == 7200

    def test_env_var_config_path(self, tmp_path, monkeypatch):
        config_data = {"server": {"port": 7777}}
        config_file = tmp_path / "env_config.yaml"
        config_file.write_text(yaml.dump(config_data))
        monkeypatch.setenv("MAKEMKV_MCP_CONFIG", str(config_file))

        config = load_config()
        assert config.server.port == 7777


class TestSaveConfig:
    def test_save_creates_file(self, tmp_path):
        config_path = tmp_path / "subdir" / "config.yaml"
        result = save_default_config(str(config_path))
        assert result == config_path
        assert config_path.exists()

    def test_saved_config_is_valid(self, tmp_path):
        config_path = tmp_path / "config.yaml"
        save_default_config(str(config_path))

        with open(config_path) as f:
            data = yaml.safe_load(f)

        # Should be loadable
        config = AppConfig(**data)
        assert config.server.port == 8099


class TestConfigValidation:
    def test_invalid_transport_raises(self):
        with pytest.raises(Exception):
            AppConfig(server={"transport": "invalid"})

    def test_invalid_strategy_raises(self):
        with pytest.raises(Exception):
            AppConfig(auto_rip={"strategy": "invalid"})
