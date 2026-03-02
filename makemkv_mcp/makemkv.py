"""makemkvcon CLI wrapper — output parser, data classes, and async runner."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

# --- Regex patterns for makemkvcon -r output ---

RE_DRV = re.compile(
    r'^DRV:(\d+),(\d+),(\d+),(\d+),"(.*)","(.*)","(.*)"$'
)
RE_CINFO = re.compile(r'^CINFO:(\d+),(\d+),"(.*)"$')
RE_TINFO = re.compile(r'^TINFO:(\d+),(\d+),(\d+),"(.*)"$')
RE_SINFO = re.compile(r'^SINFO:(\d+),(\d+),(\d+),(\d+),"(.*)"$')
RE_TCOUNT = re.compile(r"^TCOUNT:(\d+)$")
RE_MSG = re.compile(r'^MSG:(\d+),\d+,\d+,"(.*)"')
RE_PRGV = re.compile(r"^PRGV:(\d+),(\d+),(\d+)$")
RE_PRGT = re.compile(r'^PRGT:(\d+),(\d+),"(.*)"$')
RE_PRGC = re.compile(r'^PRGC:(\d+),(\d+),"(.*)"$')

# --- Known attribute IDs ---

TITLE_ATTRS = {
    2: "name",
    8: "chapter_count",
    9: "duration",
    10: "disk_size_human",
    11: "disk_size_bytes",
    16: "source_filename",
    27: "output_filename",
    28: "description",
}

STREAM_ATTRS = {
    1: "type",
    3: "lang_code",
    4: "lang_name",
    5: "codec_id",
    6: "codec_short",
    7: "codec_long",
    19: "video_resolution",
    20: "video_aspect_ratio",
    21: "video_framerate",
    22: "audio_sample_rate",
    24: "audio_channels",
}


# --- Data Classes ---


@dataclass
class DriveInfo:
    index: int
    visible: int
    enabled: int
    flags: int
    drive_name: str
    disc_name: str
    device: str

    @property
    def has_disc(self) -> bool:
        return self.visible > 0 and self.disc_name != ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "visible": self.visible,
            "enabled": self.enabled,
            "flags": self.flags,
            "drive_name": self.drive_name,
            "disc_name": self.disc_name,
            "device": self.device,
            "has_disc": self.has_disc,
        }


@dataclass
class StreamInfo:
    index: int
    attrs: dict[int, str] = field(default_factory=dict)

    @property
    def type(self) -> str:
        return self.attrs.get(1, "Unknown")

    @property
    def lang_code(self) -> str:
        return self.attrs.get(3, "")

    @property
    def lang_name(self) -> str:
        return self.attrs.get(4, "")

    @property
    def codec(self) -> str:
        return self.attrs.get(6, self.attrs.get(7, ""))

    @property
    def description(self) -> str:
        parts = [self.type]
        if self.attrs.get(19):
            parts.append(self.attrs[19])
        if self.codec:
            parts.append(self.codec)
        if self.attrs.get(24):
            parts.append(f"{self.attrs[24]}ch")
        if self.lang_name:
            parts.append(self.lang_name)
        return " / ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "type": self.type,
            "lang_code": self.lang_code,
            "lang_name": self.lang_name,
            "codec": self.codec,
            "description": self.description,
            "attrs": dict(self.attrs),
        }


@dataclass
class TitleInfo:
    index: int
    attrs: dict[int, str] = field(default_factory=dict)
    streams: dict[int, StreamInfo] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.attrs.get(2, f"Title {self.index}")

    @property
    def duration(self) -> str:
        return self.attrs.get(9, "0:00:00")

    @property
    def duration_seconds(self) -> int:
        dur = self.duration
        parts = dur.split(":")
        try:
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            elif len(parts) == 2:
                return int(parts[0]) * 60 + int(parts[1])
            else:
                return 0
        except ValueError:
            return 0

    @property
    def size_bytes(self) -> int:
        try:
            return int(self.attrs.get(11, "0"))
        except ValueError:
            return 0

    @property
    def size_human(self) -> str:
        if self.attrs.get(10):
            return self.attrs[10]
        # Fallback: compute from bytes
        b = self.size_bytes
        if b >= 1_000_000_000:
            return f"{b / 1_000_000_000:.1f} GB"
        elif b >= 1_000_000:
            return f"{b / 1_000_000:.1f} MB"
        elif b >= 1_000:
            return f"{b / 1_000:.1f} KB"
        return f"{b} B"

    @property
    def chapters(self) -> int:
        try:
            return int(self.attrs.get(8, "0"))
        except ValueError:
            return 0

    @property
    def output_filename(self) -> str:
        return self.attrs.get(27, "")

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "duration": self.duration,
            "duration_seconds": self.duration_seconds,
            "size_bytes": self.size_bytes,
            "size_human": self.size_human,
            "chapters": self.chapters,
            "output_filename": self.output_filename,
            "streams": {k: v.to_dict() for k, v in self.streams.items()},
        }


@dataclass
class DiscInfo:
    attrs: dict[int, str] = field(default_factory=dict)
    titles: dict[int, TitleInfo] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.attrs.get(2, "Unknown Disc")

    @property
    def volume_name(self) -> str:
        return self.attrs.get(30, "")

    @property
    def title_count(self) -> int:
        return len(self.titles)

    @property
    def longest_title(self) -> Optional[TitleInfo]:
        if not self.titles:
            return None
        return max(self.titles.values(), key=lambda t: t.duration_seconds)

    def titles_above_duration(self, min_seconds: int) -> list[TitleInfo]:
        return [t for t in self.titles.values() if t.duration_seconds >= min_seconds]

    def to_dict(self) -> dict[str, Any]:
        longest = self.longest_title
        return {
            "name": self.name,
            "volume_name": self.volume_name,
            "title_count": self.title_count,
            "longest_title_index": longest.index if longest else None,
            "titles": {k: v.to_dict() for k, v in self.titles.items()},
        }


@dataclass
class RipProgress:
    current: int
    total: int
    max_val: int

    @property
    def percentage(self) -> float:
        if self.max_val <= 0:
            return 0.0
        return min((self.current / self.max_val) * 100.0, 100.0)


# --- Parser ---


class MakeMKVParser:
    """Static methods to parse makemkvcon -r output lines."""

    @staticmethod
    def parse_drives(lines: list[str]) -> list[DriveInfo]:
        drives = []
        for line in lines:
            m = RE_DRV.match(line)
            if m:
                drives.append(
                    DriveInfo(
                        index=int(m.group(1)),
                        visible=int(m.group(2)),
                        enabled=int(m.group(3)),
                        flags=int(m.group(4)),
                        drive_name=m.group(5),
                        disc_name=m.group(6),
                        device=m.group(7),
                    )
                )
        return drives

    @staticmethod
    def parse_disc_info(lines: list[str]) -> DiscInfo:
        disc = DiscInfo()
        for line in lines:
            # CINFO
            m = RE_CINFO.match(line)
            if m:
                attr_id = int(m.group(1))
                disc.attrs[attr_id] = m.group(3)
                continue

            # TINFO
            m = RE_TINFO.match(line)
            if m:
                title_idx = int(m.group(1))
                attr_id = int(m.group(2))
                value = m.group(4)
                if title_idx not in disc.titles:
                    disc.titles[title_idx] = TitleInfo(index=title_idx)
                disc.titles[title_idx].attrs[attr_id] = value
                continue

            # SINFO
            m = RE_SINFO.match(line)
            if m:
                title_idx = int(m.group(1))
                stream_idx = int(m.group(2))
                attr_id = int(m.group(3))
                value = m.group(5)
                if title_idx not in disc.titles:
                    disc.titles[title_idx] = TitleInfo(index=title_idx)
                title = disc.titles[title_idx]
                if stream_idx not in title.streams:
                    title.streams[stream_idx] = StreamInfo(index=stream_idx)
                title.streams[stream_idx].attrs[attr_id] = value
                continue

        return disc

    @staticmethod
    def parse_progress(line: str) -> Optional[RipProgress]:
        m = RE_PRGV.match(line)
        if m:
            return RipProgress(
                current=int(m.group(1)),
                total=int(m.group(2)),
                max_val=int(m.group(3)),
            )
        return None

    @staticmethod
    def parse_message(line: str) -> Optional[tuple[int, str]]:
        m = RE_MSG.match(line)
        if m:
            return (int(m.group(1)), m.group(2))
        return None


# --- Async Runner ---


class MakeMKVRunner:
    """Async wrapper around the makemkvcon binary."""

    def __init__(self, binary: str = "makemkvcon", timeout: int = 7200):
        self.binary = binary
        self.timeout = timeout

    async def _run(
        self,
        args: list[str],
        timeout: Optional[int] = None,
        on_line: Optional[Callable[[str], None]] = None,
    ) -> list[str]:
        """Run makemkvcon as subprocess, stream stdout line by line."""
        cmd = [self.binary, "-r", "--progress=-same"] + args
        effective_timeout = timeout or self.timeout

        logger.debug("Running: %s", " ".join(cmd))

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        lines: list[str] = []
        try:
            async with asyncio.timeout(effective_timeout):
                assert proc.stdout is not None
                async for raw_line in proc.stdout:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if line:
                        lines.append(line)
                        if on_line:
                            on_line(line)
                await proc.wait()
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise TimeoutError(
                f"makemkvcon timed out after {effective_timeout} seconds"
            )

        if proc.returncode != 0:
            stderr_data = b""
            if proc.stderr:
                stderr_data = await proc.stderr.read()
            logger.warning(
                "makemkvcon exited with code %d: %s",
                proc.returncode,
                stderr_data.decode("utf-8", errors="replace"),
            )

        return lines

    async def list_drives(self) -> list[DriveInfo]:
        """List available optical drives."""
        lines = await self._run(["info", "disc:9999"])
        return MakeMKVParser.parse_drives(lines)

    async def scan_disc(self, drive_index: int = 0) -> DiscInfo:
        """Scan a disc for title and stream information."""
        lines = await self._run(["info", f"disc:{drive_index}"])
        return MakeMKVParser.parse_disc_info(lines)

    async def rip_title(
        self,
        drive_index: int,
        title_index: int,
        output_dir: str,
        on_progress: Optional[Callable[[RipProgress], None]] = None,
    ) -> dict[str, Any]:
        """Rip a single title from disc."""
        out = Path(output_dir).expanduser()
        out.mkdir(parents=True, exist_ok=True)

        messages: list[str] = []

        def _on_line(line: str) -> None:
            if on_progress:
                prog = MakeMKVParser.parse_progress(line)
                if prog:
                    on_progress(prog)
            msg = MakeMKVParser.parse_message(line)
            if msg:
                messages.append(msg[1])

        try:
            await self._run(
                ["mkv", f"disc:{drive_index}", str(title_index), str(out)],
                on_line=_on_line,
            )
            files = [str(f) for f in out.iterdir() if f.suffix == ".mkv"]
            return {
                "success": True,
                "output_dir": str(out),
                "files": files,
                "messages": messages,
            }
        except Exception as e:
            return {
                "success": False,
                "output_dir": str(out),
                "files": [],
                "messages": messages + [str(e)],
            }

    async def rip_all_titles(
        self,
        drive_index: int,
        output_dir: str,
        on_progress: Optional[Callable[[RipProgress], None]] = None,
    ) -> dict[str, Any]:
        """Rip all titles from disc."""
        out = Path(output_dir).expanduser()
        out.mkdir(parents=True, exist_ok=True)

        messages: list[str] = []

        def _on_line(line: str) -> None:
            if on_progress:
                prog = MakeMKVParser.parse_progress(line)
                if prog:
                    on_progress(prog)
            msg = MakeMKVParser.parse_message(line)
            if msg:
                messages.append(msg[1])

        try:
            await self._run(
                ["mkv", f"disc:{drive_index}", "all", str(out)],
                on_line=_on_line,
            )
            files = [str(f) for f in out.iterdir() if f.suffix == ".mkv"]
            return {
                "success": True,
                "output_dir": str(out),
                "files": files,
                "messages": messages,
            }
        except Exception as e:
            return {
                "success": False,
                "output_dir": str(out),
                "files": [],
                "messages": messages + [str(e)],
            }

    async def backup_disc(
        self,
        drive_index: int,
        output_dir: str,
        on_progress: Optional[Callable[[RipProgress], None]] = None,
    ) -> dict[str, Any]:
        """Full disc backup."""
        out = Path(output_dir).expanduser()
        out.mkdir(parents=True, exist_ok=True)

        messages: list[str] = []

        def _on_line(line: str) -> None:
            if on_progress:
                prog = MakeMKVParser.parse_progress(line)
                if prog:
                    on_progress(prog)
            msg = MakeMKVParser.parse_message(line)
            if msg:
                messages.append(msg[1])

        try:
            await self._run(
                ["backup", f"disc:{drive_index}", str(out)],
                on_line=_on_line,
            )
            return {
                "success": True,
                "output_dir": str(out),
                "files": [],
                "messages": messages,
            }
        except Exception as e:
            return {
                "success": False,
                "output_dir": str(out),
                "files": [],
                "messages": messages + [str(e)],
            }

    async def eject_drive(self, drive_index: int) -> bool:
        """Eject disc using platform-specific method."""
        if sys.platform == "linux":
            from makemkv_mcp.platform.linux import eject

            return await eject(drive_index)
        elif sys.platform == "darwin":
            from makemkv_mcp.platform.darwin import eject

            return await eject(drive_index)
        elif sys.platform == "win32":
            from makemkv_mcp.platform.windows import eject

            return await eject(drive_index)
        else:
            logger.warning("Eject not supported on platform: %s", sys.platform)
            return False
