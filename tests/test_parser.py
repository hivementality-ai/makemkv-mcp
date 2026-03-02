"""Tests for makemkvcon output parsing."""

from __future__ import annotations

import pytest

from makemkv_mcp.makemkv import (
    DiscInfo,
    DriveInfo,
    MakeMKVParser,
    RipProgress,
    TitleInfo,
)


class TestDriveParsing:
    def test_parses_three_drives(self, sample_drive_output):
        drives = MakeMKVParser.parse_drives(sample_drive_output)
        assert len(drives) == 3

    def test_first_drive_has_disc(self, sample_drive_output):
        drives = MakeMKVParser.parse_drives(sample_drive_output)
        assert drives[0].has_disc is True

    def test_other_drives_empty(self, sample_drive_output):
        drives = MakeMKVParser.parse_drives(sample_drive_output)
        assert drives[1].has_disc is False
        assert drives[2].has_disc is False

    def test_correct_drive_name(self, sample_drive_output):
        drives = MakeMKVParser.parse_drives(sample_drive_output)
        assert drives[0].drive_name == "BD-RE ASUS BW-16D1HT 3.10"

    def test_correct_disc_name(self, sample_drive_output):
        drives = MakeMKVParser.parse_drives(sample_drive_output)
        assert drives[0].disc_name == "BLADE_RUNNER_2049"

    def test_correct_index(self, sample_drive_output):
        drives = MakeMKVParser.parse_drives(sample_drive_output)
        assert drives[0].index == 0
        assert drives[1].index == 1
        assert drives[2].index == 2

    def test_correct_device(self, sample_drive_output):
        drives = MakeMKVParser.parse_drives(sample_drive_output)
        assert drives[0].device == "/dev/sr0"

    def test_empty_input_returns_empty(self):
        drives = MakeMKVParser.parse_drives([])
        assert drives == []

    def test_non_drv_lines_ignored(self):
        lines = [
            'MSG:1234,0,0,"Some message"',
            'TINFO:0,2,0,"Title"',
            'DRV:0,2,999,1,"Drive","Disc","/dev/sr0"',
        ]
        drives = MakeMKVParser.parse_drives(lines)
        assert len(drives) == 1


class TestDiscInfoParsing:
    def test_parses_disc_name(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        assert disc.name == "Blade Runner 2049"

    def test_parses_volume_name(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        assert disc.volume_name == "BLADE_RUNNER_2049"

    def test_correct_title_count(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        assert disc.title_count == 3

    def test_title_duration_parsing(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        # 2:43:24 = 2*3600 + 43*60 + 24 = 9804
        assert disc.titles[0].duration == "2:43:24"
        assert disc.titles[0].duration_seconds == 9804

    def test_title_size_bytes(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        assert disc.titles[0].size_bytes == 48556478464

    def test_title_output_filename(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        assert disc.titles[0].output_filename == "title00.mkv"

    def test_longest_title(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        longest = disc.longest_title
        assert longest is not None
        assert longest.index == 0
        assert longest.duration_seconds == 9804

    def test_titles_above_duration(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        # Filter titles above 10 minutes (600 seconds)
        filtered = disc.titles_above_duration(600)
        assert len(filtered) == 2  # Title 0 (2:43:24) and Title 1 (0:22:15)
        indices = {t.index for t in filtered}
        assert indices == {0, 1}

    def test_stream_parsing_video(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        stream = disc.titles[0].streams[0]
        assert stream.type == "Video"
        assert "1920x1080" in stream.description

    def test_stream_parsing_audio(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        stream = disc.titles[0].streams[1]
        assert stream.type == "Audio"
        assert stream.lang_name == "English"
        assert stream.lang_code == "eng"
        assert "DTS-HD MA" in stream.codec

    def test_stream_parsing_subtitle(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        stream = disc.titles[0].streams[2]
        assert stream.type == "Subtitle"
        assert stream.lang_name == "English"

    def test_stream_description_format(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        # Audio stream should have codec, channels, language
        audio = disc.titles[0].streams[1]
        desc = audio.description
        assert "Audio" in desc
        assert "DTS-HD MA" in desc
        assert "8ch" in desc
        assert "English" in desc

    def test_to_dict_structure(self, sample_disc_output):
        disc = MakeMKVParser.parse_disc_info(sample_disc_output)
        d = disc.to_dict()
        assert "name" in d
        assert "titles" in d
        assert "title_count" in d
        assert 0 in d["titles"]
        title = d["titles"][0]
        assert "streams" in title
        assert "duration" in title

    def test_empty_input(self):
        disc = MakeMKVParser.parse_disc_info([])
        assert disc.title_count == 0
        assert disc.name == "Unknown Disc"


class TestProgressParsing:
    def test_parses_prgv_line(self):
        prog = MakeMKVParser.parse_progress("PRGV:500,1000,1000")
        assert prog is not None
        assert prog.current == 500
        assert prog.total == 1000
        assert prog.max_val == 1000

    def test_percentage_calculation(self):
        prog = MakeMKVParser.parse_progress("PRGV:250,1000,1000")
        assert prog is not None
        assert prog.percentage == pytest.approx(25.0)

    def test_100_percent_at_completion(self):
        prog = MakeMKVParser.parse_progress("PRGV:1000,1000,1000")
        assert prog is not None
        assert prog.percentage == pytest.approx(100.0)

    def test_non_prgv_returns_none(self):
        assert MakeMKVParser.parse_progress('MSG:1234,0,0,"test"') is None
        assert MakeMKVParser.parse_progress("DRV:0,0,0,0") is None
        assert MakeMKVParser.parse_progress("") is None


class TestMessageParsing:
    def test_parses_msg_line(self):
        result = MakeMKVParser.parse_message('MSG:1234,0,1,"Operation completed successfully"')
        assert result is not None
        assert result[0] == 1234
        assert result[1] == "Operation completed successfully"

    def test_non_msg_returns_none(self):
        assert MakeMKVParser.parse_message("PRGV:0,0,0") is None
        assert MakeMKVParser.parse_message("") is None


class TestTitleInfoUnit:
    def test_duration_hms(self):
        title = TitleInfo(index=0, attrs={9: "1:30:45"})
        assert title.duration_seconds == 5445

    def test_duration_ms(self):
        title = TitleInfo(index=0, attrs={9: "22:15"})
        assert title.duration_seconds == 1335

    def test_duration_invalid(self):
        title = TitleInfo(index=0, attrs={9: "invalid"})
        assert title.duration_seconds == 0

    def test_duration_no_attr(self):
        title = TitleInfo(index=0)
        assert title.duration == "0:00:00"
        assert title.duration_seconds == 0

    def test_size_human_from_attr(self):
        title = TitleInfo(index=0, attrs={10: "45.2 GB"})
        assert title.size_human == "45.2 GB"

    def test_size_human_computed_gb(self):
        title = TitleInfo(index=0, attrs={11: "5000000000"})
        assert "GB" in title.size_human

    def test_size_human_computed_mb(self):
        title = TitleInfo(index=0, attrs={11: "5000000"})
        assert "MB" in title.size_human

    def test_name_default(self):
        title = TitleInfo(index=3)
        assert title.name == "Title 3"

    def test_chapters(self):
        title = TitleInfo(index=0, attrs={8: "33"})
        assert title.chapters == 33


class TestDriveInfo:
    def test_to_dict(self):
        drive = DriveInfo(
            index=0, visible=2, enabled=999, flags=1,
            drive_name="Test Drive", disc_name="TEST_DISC", device="/dev/sr0",
        )
        d = drive.to_dict()
        assert d["index"] == 0
        assert d["has_disc"] is True
        assert d["drive_name"] == "Test Drive"

    def test_has_disc_false_when_empty(self):
        drive = DriveInfo(
            index=0, visible=0, enabled=999, flags=0,
            drive_name="", disc_name="", device="",
        )
        assert drive.has_disc is False
