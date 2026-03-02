"""Pydantic v2 configuration models and YAML loader."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, Field


class ServerConfig(BaseModel):
    host: str = Field(default="0.0.0.0", description="Server bind address")
    port: int = Field(default=8099, description="Server port")
    transport: Literal["stdio", "streamable_http"] = Field(
        default="stdio", description="MCP transport type"
    )


class MakeMKVConfig(BaseModel):
    binary: str = Field(default="makemkvcon", description="Path or name of makemkvcon binary")
    default_output: str = Field(
        default="~/makemkv-output", description="Default output directory for rips"
    )
    min_title_length: int = Field(
        default=120, description="Minimum title duration in seconds for auto-rip filtering"
    )
    timeout: int = Field(default=7200, description="Max seconds for a single rip operation")


class AutoRipConfig(BaseModel):
    enabled: bool = Field(default=False, description="Enable auto-rip on disc insertion")
    poll_interval: int = Field(default=30, description="Seconds between drive polls")
    strategy: Literal["longest", "all", "min_duration"] = Field(
        default="longest", description="Auto-rip title selection strategy"
    )
    eject_after: bool = Field(default=True, description="Eject disc after successful rip")


class NotificationConfig(BaseModel):
    agent_notify: bool = Field(default=True, description="Send notifications back to MCP agent")
    discord_webhook: Optional[str] = Field(
        default=None, description="Discord webhook URL"
    )
    webhook_url: Optional[str] = Field(
        default=None, description="Generic webhook URL (POST JSON)"
    )


class AppConfig(BaseModel):
    server: ServerConfig = Field(default_factory=ServerConfig)
    makemkv: MakeMKVConfig = Field(default_factory=MakeMKVConfig)
    auto_rip: AutoRipConfig = Field(default_factory=AutoRipConfig)
    notifications: NotificationConfig = Field(default_factory=NotificationConfig)


def _default_config_dir() -> Path:
    """Return platform-specific default config directory."""
    if sys.platform == "linux":
        return Path.home() / ".config" / "makemkv-mcp"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "makemkv-mcp"
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
        return Path(appdata) / "makemkv-mcp"
    else:
        return Path.home() / ".config" / "makemkv-mcp"


def _default_config_path() -> Path:
    """Return platform-specific default config file path."""
    return _default_config_dir() / "config.yaml"


def load_config(path: Optional[str] = None) -> AppConfig:
    """Load configuration from YAML file, env var, or defaults.

    Priority: explicit path > MAKEMKV_MCP_CONFIG env var > platform default > defaults
    """
    config_path: Optional[Path] = None

    if path:
        config_path = Path(path)
    elif env_path := os.environ.get("MAKEMKV_MCP_CONFIG"):
        config_path = Path(env_path)
    else:
        default = _default_config_path()
        if default.exists():
            config_path = default

    if config_path and config_path.exists():
        with open(config_path) as f:
            data = yaml.safe_load(f) or {}
        return AppConfig(**data)

    return AppConfig()


def save_default_config(path: Optional[str] = None) -> Path:
    """Write default configuration to disk. Returns the path written to."""
    config_path = Path(path) if path else _default_config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)

    config = AppConfig()
    data = config.model_dump()

    with open(config_path, "w") as f:
        yaml.dump(data, f, default_flow_style=False, sort_keys=False)

    return config_path
