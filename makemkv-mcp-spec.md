# makemkv-mcp — Full Project Specification

## Overview

`hivementality/makemkv-mcp` is a standalone MCP (Model Context Protocol) server that wraps the `makemkvcon` command-line tool, exposing disc ripping capabilities as tools that any MCP-compatible client (Hivemind, Claude Desktop, etc.) can call over a network or locally.

It runs on the machine that has MakeMKV installed and an optical drive attached. The MCP client connects to it remotely (via Streamable HTTP) or locally (via stdio).

---

## Architecture

```
┌──────────────────────────────┐       ┌──────────────────────────────┐
│     MCP Client               │       │   Machine with Drive         │
│  (Hivemind / Claude Desktop) │       │                              │
│                              │ HTTP  │   makemkv-mcp server         │
│  User says "rip my disc"     │◄─────►│   ┌──────────────────────┐   │
│  Agent calls MCP tools       │  LAN  │   │ FastMCP Server       │   │
│                              │       │   │ wraps makemkvcon      │   │
│                              │       │   │ manages job queue     │   │
│                              │       │   │ monitors drives       │   │
│                              │       │   │ sends notifications   │   │
│                              │       │   └──────────────────────┘   │
│                              │       │                              │
│                              │       │   /dev/sr0 (optical drive)   │
│                              │       │   /output (ripped files)     │
└──────────────────────────────┘       └──────────────┬───────────────┘
                                                      │
                                            NFS/SMB or local storage
                                                      │
                                       ┌──────────────▼──────────┐
                                       │  NAS / Media Library     │
                                       │  (Plex / Jellyfin)       │
                                       └─────────────────────────┘
```

---

## Tech Stack

- **Language**: Python 3.10+
- **MCP Framework**: `mcp[cli]` (FastMCP from the official Python SDK)
- **Validation**: Pydantic v2
- **HTTP Client**: httpx (for webhooks/notifications)
- **Config**: PyYAML
- **Job Persistence**: aiosqlite
- **Containerization**: Docker (optional)
- **Transports**: stdio (local) + Streamable HTTP (remote/network)

---

## Repository Structure

```
hivementality/makemkv-mcp/
├── README.md                    # Full documentation (see below)
├── LICENSE                      # MIT
├── pyproject.toml               # Package config with hatchling build
├── config.example.yaml          # Example configuration file
├── install.sh                   # Linux/macOS installer script
├── install.ps1                  # Windows PowerShell installer script
├── Dockerfile                   # Docker image
├── docker-compose.yaml          # Docker Compose for easy deployment
├── makemkv_mcp/
│   ├── __init__.py              # Package init, __version__
│   ├── server.py                # MCP server entry point with all tools
│   ├── makemkv.py               # makemkvcon wrapper, output parser, runner
│   ├── jobs.py                  # Async job queue backed by aiosqlite
│   ├── notifications.py         # Agent callback + Discord + generic webhook
│   ├── drive_monitor.py         # Drive polling / auto-rip daemon
│   ├── config.py                # Pydantic config models + YAML loader
│   └── platform/
│       ├── __init__.py
│       ├── linux.py             # Linux-specific: udev, /dev/sr0, eject
│       ├── darwin.py            # macOS-specific: diskutil, drutil eject
│       └── windows.py           # Windows-specific: WMI drive detection, PowerShell eject
├── systemd/
│   └── makemkv-mcp.service      # Linux systemd unit file
├── launchd/
│   └── com.hivementality.makemkv-mcp.plist  # macOS launchd plist
├── windows/
│   └── install-service.ps1      # Windows service installer (NSSM or native)
└── tests/
    ├── __init__.py
    ├── conftest.py              # Shared fixtures
    ├── test_parser.py           # Tests for makemkvcon output parsing
    ├── test_jobs.py             # Tests for job queue
    ├── test_config.py           # Tests for config loading/saving
    ├── test_notifications.py    # Tests for notification system
    └── test_server.py           # Integration tests for MCP tools
```

---

## Module Specifications

### 1. `makemkv_mcp/config.py`

Pydantic v2 models for all configuration. YAML-based config file.

**Config Sections:**

```yaml
server:
  host: "0.0.0.0"
  port: 8099
  transport: "stdio"                # "stdio" or "streamable_http"

makemkv:
  binary: "makemkvcon"              # Path or name of makemkvcon binary
  default_output: "~/makemkv-output"
  min_title_length: 120             # Seconds, for auto-rip filtering
  timeout: 7200                     # Max seconds for a single rip

auto_rip:
  enabled: false
  poll_interval: 30                 # Seconds between drive polls
  strategy: "longest"               # "longest", "all", or "min_duration"
  eject_after: true                 # Eject disc after successful rip

notifications:
  agent_notify: true                # Send notifications back to MCP agent
  discord_webhook: null             # Discord webhook URL
  webhook_url: null                 # Generic webhook URL (POST JSON)
```

**Functions:**
- `load_config(path: Optional[str]) -> AppConfig` — Load from YAML, env var, or defaults
- `save_default_config(path: Optional[str]) -> Path` — Write defaults to disk

**Platform-specific default config locations:**
- Linux: `~/.config/makemkv-mcp/config.yaml`
- macOS: `~/Library/Application Support/makemkv-mcp/config.yaml`
- Windows: `%APPDATA%\makemkv-mcp\config.yaml`

---

### 2. `makemkv_mcp/makemkv.py`

Wraps the `makemkvcon` CLI tool. Handles invocation, output parsing, and progress streaming.

**Key Concept: Machine-Readable Output**

`makemkvcon -r` outputs structured lines. The main line types are:

| Prefix | Format | Description |
|--------|--------|-------------|
| `DRV` | `DRV:index,visible,enabled,flags,"drive_name","disc_name","device"` | Drive info |
| `CINFO` | `CINFO:attr_id,attr_code,"value"` | Disc-level attribute |
| `TINFO` | `TINFO:title_idx,attr_id,attr_code,"value"` | Title attribute |
| `SINFO` | `SINFO:title_idx,stream_idx,attr_id,attr_code,"value"` | Stream attribute |
| `TCOUNT` | `TCOUNT:N` | Number of titles |
| `MSG` | `MSG:code,flags,count,"message"` | Status/error message |
| `PRGV` | `PRGV:current,total,max` | Progress values |
| `PRGT` | `PRGT:code,id,"name"` | Progress task title |
| `PRGC` | `PRGC:code,id,"name"` | Progress task chapter |

**Known Attribute IDs (for TINFO):**
- 2 = Name
- 8 = Chapter count
- 9 = Duration (H:MM:SS)
- 10 = Disk size (human)
- 11 = Disk size (bytes)
- 16 = Source filename
- 27 = Output filename
- 28 = Description

**Known Attribute IDs (for SINFO):**
- 1 = Type (Video/Audio/Subtitle)
- 3 = Language code
- 4 = Language name
- 5 = Codec ID
- 6 = Codec short name
- 7 = Codec long name
- 19 = Video resolution
- 20 = Video aspect ratio
- 21 = Video framerate
- 22 = Audio sample rate
- 24 = Audio channel count

**Data Classes:**
- `DriveInfo` — index, visible, enabled, flags, drive_name, disc_name, has_disc property
- `StreamInfo` — index, attrs dict, properties for type, lang, codec, description
- `TitleInfo` — index, attrs dict, streams dict, properties for name, duration, duration_seconds, size_bytes, size_human, chapters, output_filename
- `DiscInfo` — attrs dict, titles dict, properties for name, volume_name, title_count, longest_title, titles_above_duration()
- `RipProgress` — current, total, max_val, percentage property

All data classes should have `to_dict()` methods for JSON serialization.

**MakeMKVParser (static methods):**
- `parse_drives(lines) -> list[DriveInfo]` — Parse DRV lines
- `parse_disc_info(lines) -> DiscInfo` — Parse CINFO/TINFO/SINFO lines
- `parse_progress(line) -> Optional[RipProgress]` — Parse single PRGV line
- `parse_message(line) -> Optional[tuple[int, str]]` — Parse MSG line

Use regex patterns for each line type.

**MakeMKVRunner (async class):**
- `__init__(binary, timeout)` — Validate binary exists in PATH
- `_run(args, timeout, on_line) -> list[str]` — Run makemkvcon as subprocess, stream stdout line by line, support progress callback, handle timeout
- `list_drives() -> list[DriveInfo]` — `makemkvcon -r info disc:9999`
- `scan_disc(drive_index) -> DiscInfo` — `makemkvcon -r info disc:N`
- `rip_title(drive_index, title_index, output_dir, on_progress) -> dict` — `makemkvcon mkv disc:N T /path`
- `rip_all_titles(drive_index, output_dir, on_progress) -> dict` — `makemkvcon mkv disc:N all /path`
- `backup_disc(drive_index, output_dir, on_progress) -> dict` — `makemkvcon backup disc:N /path`
- `eject_drive(drive_index) -> bool` — Platform-specific eject

Always use `-r` flag and `--progress=-same` for machine-readable output.

Rip/backup methods return: `{"success": bool, "output_dir": str, "files": list[str], "messages": list[str]}`

---

### 3. `makemkv_mcp/jobs.py`

Persistent async job queue using aiosqlite.

**JobStatus enum:** queued, running, completed, failed, cancelled

**JobType enum:** rip_title, rip_all, backup

**RipJob dataclass:**
- id (str, uuid4 truncated to 8 chars)
- job_type, drive_index, title_index (optional), output_dir
- status, progress (0-100), progress_message
- created_at, started_at, completed_at (timestamps)
- result (optional dict), error (optional str)
- disc_name
- `to_dict()` method (includes computed duration_seconds)

**JobQueue class:**
- `__init__(db_path)` — Platform-specific default DB location
- `initialize()` — Create SQLite table, load active jobs into memory
- `close()` — Close DB connection
- `create_job(job_type, drive_index, output_dir, title_index, disc_name) -> RipJob`
- `update_job(job_id, status, progress, progress_message, result, error) -> Optional[RipJob]`
- `get_job(job_id) -> Optional[RipJob]` — Memory first, then DB
- `list_jobs(status_filter, limit) -> list[RipJob]`
- `cancel_job(job_id) -> Optional[RipJob]`
- `has_active_job_for_drive(drive_index) -> bool` — Prevent double-ripping

Use asyncio.Lock for thread safety. Jobs table schema:

```sql
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    drive_index INTEGER NOT NULL,
    title_index INTEGER,
    output_dir TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    progress REAL DEFAULT 0.0,
    progress_message TEXT DEFAULT '',
    created_at REAL NOT NULL,
    started_at REAL,
    completed_at REAL,
    result TEXT,         -- JSON string
    error TEXT,
    disc_name TEXT DEFAULT ''
);
```

---

### 4. `makemkv_mcp/notifications.py`

Notification system for rip lifecycle events.

**EventType constants:**
- disc_detected, rip_started, rip_progress, rip_completed, rip_failed, disc_ejected

**NotificationManager class:**
- `__init__(config: NotificationConfig)`
- `register_agent_callback(callback)` — For MCP agent notifications
- `notify(event_type, data)` — Fan out to all configured channels
- `notify_job_event(event_type, job: RipJob)` — Convenience wrapper
- `_notify_agent(event_type, data)` — Call registered callbacks
- `_notify_discord(event_type, data)` — POST to Discord webhook with rich embeds
- `_notify_webhook(data)` — POST JSON to generic webhook URL

**Discord embeds** should include:
- Color coded by event type (blue=detected, orange=started, green=completed, red=failed, purple=ejected)
- Emoji in title (💿, 🔄, ✅, ❌, ⏏️)
- Fields for: disc name, job ID, status, progress (if running), duration (if completed), error (if failed)

---

### 5. `makemkv_mcp/drive_monitor.py`

Background polling daemon for automatic disc detection and ripping.

**DriveMonitor class:**
- `__init__(runner, job_queue, notifier, auto_rip_config, makemkv_config)`
- `start()` — Start asyncio polling task
- `stop()` — Cancel polling task
- `is_running` property
- `_poll_loop()` — Loop with sleep(poll_interval)
- `_check_drives()` — List drives, detect new discs, trigger auto-rip
- `_auto_rip(drive_index, disc_info)` — Create job based on strategy

**Disc detection logic:**
- Maintain `_known_discs: dict[int, str]` mapping drive_index to disc fingerprint
- Fingerprint = md5(drive_name + disc_name)[:12]
- When a new fingerprint appears, scan the disc and fire disc_detected notification
- When a fingerprint disappears, log disc removal

**Auto-rip strategies:**
- `longest` — Rip only the longest title
- `all` — Rip all titles
- `min_duration` — Rip titles above `makemkv.min_title_length` seconds

Don't start auto-rip if there's already an active job for that drive.

---

### 6. `makemkv_mcp/platform/linux.py`, `darwin.py`, `windows.py`

Platform-specific utilities:

**Linux:**
- Eject via `eject /dev/srN`
- Device paths: `/dev/sr0`, `/dev/sr1`, etc.
- Optional: udev rule template for disc insertion events

**macOS:**
- Eject via `drutil eject`
- Device detection via `diskutil list`

**Windows:**
- Eject via PowerShell + WMI/COM
- Drive detection via WMI `Win32_CDROMDrive`

---

### 7. `makemkv_mcp/server.py`

Main MCP server. Uses FastMCP with lifespan management.

**Lifespan:**
- Load config
- Create MakeMKVRunner
- Initialize JobQueue
- Create NotificationManager
- Create DriveMonitor, start if auto_rip.enabled
- Yield state dict
- On shutdown: stop monitor, close job queue

**CLI entry point (`main()`):**
```
usage: makemkv-mcp [--transport {stdio,streamable_http}] [--port PORT]
                   [--host HOST] [--config PATH] [--init-config]
```
- `--init-config` writes default config and exits
- Default transport from config, overridable via CLI
- Logging to stderr (important for stdio transport)

**MCP Tools (10 tools):**

| Tool Name | Annotations | Description |
|-----------|------------|-------------|
| `makemkv_list_drives` | readOnly, idempotent | List optical drives and disc status |
| `makemkv_scan_disc` | readOnly, idempotent | Scan disc for titles/streams |
| `makemkv_rip_title` | NOT readOnly | Start ripping a single title (async job) |
| `makemkv_rip_all` | NOT readOnly | Start ripping all titles (async job) |
| `makemkv_backup_disc` | NOT readOnly | Full disc backup (async job) |
| `makemkv_job_status` | readOnly, idempotent | Check job progress/result |
| `makemkv_list_jobs` | readOnly, idempotent | List recent jobs with filters |
| `makemkv_cancel_job` | destructive | Cancel a queued/running job |
| `makemkv_eject` | NOT readOnly | Eject disc from drive |
| `makemkv_monitor` | NOT readOnly | Start/stop/status of drive monitor |
| `makemkv_get_config` | readOnly | Get current configuration |
| `makemkv_set_config` | NOT readOnly | Update a config value at runtime |

**Input Models (Pydantic v2 BaseModel for each tool):**
- All use `ConfigDict(str_strip_whitespace=True, extra="forbid")`
- All have Field() with descriptions and constraints
- Support `response_format: ResponseFormat` (markdown/json) where applicable

**Tool Implementation Details:**

`makemkv_list_drives`:
- Calls `runner.list_drives()`
- Returns markdown table or JSON array of drive info
- Shows 💿 for loaded, ⚪ for empty

`makemkv_scan_disc`:
- Takes drive_index (default 0)
- Calls `runner.scan_disc(drive_index)`
- Uses `ctx.report_progress()` for scanning feedback
- Returns full disc info with titles, streams, durations, sizes
- Highlights the longest title

`makemkv_rip_title`:
- Takes drive_index, title_index, optional output_dir
- Checks for existing active job on drive (prevent double-rip)
- Quick-scans disc for name
- Creates job via job_queue
- Fires async task (`asyncio.create_task`) for actual rip
- Returns immediately with job ID
- The async task: updates job status, calls runner.rip_title, handles progress callbacks, updates job on completion/failure, sends notifications, optionally ejects

`makemkv_rip_all`:
- Same pattern as rip_title but uses `runner.rip_all_titles()`
- Optional min_duration filter

`makemkv_backup_disc`:
- Same pattern but uses `runner.backup_disc()`

`makemkv_job_status`:
- Takes job_id
- Returns status, progress, result, error, duration

`makemkv_list_jobs`:
- Optional status_filter, limit
- Returns summary list

`makemkv_cancel_job`:
- Takes job_id
- Calls `job_queue.cancel_job()`

`makemkv_eject`:
- Takes drive_index
- Calls `runner.eject_drive()`

`makemkv_monitor`:
- action: "start" | "stop" | "status"
- Controls the DriveMonitor

`makemkv_get_config`:
- Returns current config as YAML

`makemkv_set_config`:
- Takes dot-separated key (e.g., "auto_rip.enabled") and value
- Type-coerces value based on existing type
- Updates config object in memory (not persisted to disk)

---

## Test Specifications

### `tests/conftest.py`
- `tmp_path` fixture (built-in pytest)
- `job_queue` fixture: create temp SQLite DB, initialize, yield, close
- `sample_disc_output` fixture: return the sample TINFO/SINFO/CINFO lines
- `sample_drive_output` fixture: return sample DRV lines

### `tests/test_parser.py`

Use realistic sample `makemkvcon -r` output. Test:

**Drive parsing:**
- Parses 3 drives from sample output
- First drive has disc, others empty
- Correct drive_name, disc_name, index
- Empty input returns empty list
- Non-DRV lines are ignored

**Disc info parsing:**
- Parses disc name from CINFO
- Parses volume name
- Parses correct number of titles
- Title duration parsing (H:MM:SS -> seconds)
- Title size bytes parsing
- Title output filename
- Longest title detection
- titles_above_duration() filtering
- Stream parsing (video, audio, subtitle)
- Stream description includes resolution, codec, channel count, language
- to_dict() produces valid structure
- Empty input returns empty DiscInfo

**Progress parsing:**
- Parses PRGV line into RipProgress
- Percentage calculation
- 100% at completion
- Non-PRGV lines return None

**Message parsing:**
- Parses MSG lines with code and message
- Non-MSG lines return None

**TitleInfo unit tests:**
- Duration parsing: H:MM:SS, MM:SS, invalid
- size_human formatting (GB, MB, etc.)

**Sample Data for Tests:**
```python
SAMPLE_DRIVE_OUTPUT = [
    'DRV:0,2,999,1,"BD-RE ASUS BW-16D1HT 3.10","BLADE_RUNNER_2049","/dev/sr0"',
    'DRV:1,0,999,0,"","",""',
    'DRV:2,0,999,0,"","",""',
]

SAMPLE_DISC_INFO_OUTPUT = [
    'CINFO:1,6209,"Blu-ray disc"',
    'CINFO:2,0,"Blade Runner 2049"',
    'CINFO:30,0,"BLADE_RUNNER_2049"',
    'TCOUNT:3',
    'TINFO:0,2,0,"Blade Runner 2049"',
    'TINFO:0,8,0,"33"',
    'TINFO:0,9,0,"2:43:24"',
    'TINFO:0,10,0,"45.2 GB"',
    'TINFO:0,11,0,"48556478464"',
    'TINFO:0,27,0,"title00.mkv"',
    'SINFO:0,0,1,6209,"Video"',
    'SINFO:0,0,5,0,"V_MPEG4/ISO/AVC"',
    'SINFO:0,0,6,0,"Mpeg4 AVC High@L4.1"',
    'SINFO:0,0,19,0,"1920x1080"',
    'SINFO:0,0,20,0,"16:9"',
    'SINFO:0,1,1,6209,"Audio"',
    'SINFO:0,1,3,0,"eng"',
    'SINFO:0,1,4,0,"English"',
    'SINFO:0,1,6,0,"DTS-HD MA"',
    'SINFO:0,1,7,0,"DTS-HD Master Audio"',
    'SINFO:0,1,24,0,"8"',
    'SINFO:0,2,1,6209,"Subtitle"',
    'SINFO:0,2,3,0,"eng"',
    'SINFO:0,2,4,0,"English"',
    'SINFO:0,2,6,0,"PGS"',
    'TINFO:1,2,0,"Behind the Scenes"',
    'TINFO:1,9,0,"0:22:15"',
    'TINFO:1,10,0,"2.1 GB"',
    'TINFO:1,11,0,"2253619200"',
    'TINFO:1,27,0,"title01.mkv"',
    'TINFO:2,2,0,"Trailer"',
    'TINFO:2,9,0,"0:02:30"',
    'TINFO:2,10,0,"350 MB"',
    'TINFO:2,11,0,"367001600"',
    'TINFO:2,27,0,"title02.mkv"',
]
```

### `tests/test_jobs.py`

All async tests using `pytest-asyncio`. Use the `job_queue` fixture with temp DB.

**Job creation:**
- Create rip_title job with all fields
- Create rip_all job (title_index is None)
- Create backup job

**Job retrieval:**
- Get job by ID
- Get nonexistent returns None
- List all jobs
- List with status filter
- List with limit

**Job updates:**
- Update status to running (sets started_at)
- Update progress and message
- Update to completed (sets completed_at, stores result)
- Update to failed (stores error)
- Update nonexistent returns None

**Cancellation:**
- Cancel queued job
- Cancel nonexistent returns None

**Active job check:**
- has_active_job_for_drive returns True when queued/running job exists
- Returns False when no active jobs
- Returns False after job completed

### `tests/test_config.py`

- Load default config (no file exists)
- Load from YAML file
- Save default config creates file
- All default values are correct
- Invalid config raises validation error
- Env var config path works

### `tests/test_notifications.py`

- Agent callback is called on notify
- Discord webhook sends correct embed structure
- Generic webhook POSTs JSON
- Failed webhook doesn't crash
- Event types produce correct Discord colors/titles

### `tests/test_server.py`

Integration-level tests (mock makemkvcon):

- list_drives returns formatted output
- scan_disc returns disc info
- rip_title creates job and returns ID
- rip_title rejects when drive already active
- job_status returns correct data
- list_jobs with filter works
- cancel_job works
- monitor start/stop/status works
- get_config returns YAML
- set_config updates value

---

## Install Scripts

### `install.sh` (Linux / macOS)

```bash
#!/usr/bin/env bash
set -euo pipefail

echo "🎬 MakeMKV MCP Server Installer"
echo "================================"

# Check for Python 3.10+
PYTHON=""
for cmd in python3.12 python3.11 python3.10 python3; do
    if command -v "$cmd" &>/dev/null; then
        version=$("$cmd" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
        major=$(echo "$version" | cut -d. -f1)
        minor=$(echo "$version" | cut -d. -f2)
        if [ "$major" -ge 3 ] && [ "$minor" -ge 10 ]; then
            PYTHON="$cmd"
            break
        fi
    fi
done

if [ -z "$PYTHON" ]; then
    echo "❌ Python 3.10+ is required. Please install Python first."
    exit 1
fi
echo "✅ Found $PYTHON ($version)"

# Check for makemkvcon
if command -v makemkvcon &>/dev/null; then
    echo "✅ Found makemkvcon"
else
    echo "⚠️  makemkvcon not found in PATH."
    echo "   Install MakeMKV from https://www.makemkv.com/"
    echo "   The server will still install but commands will fail until makemkvcon is available."
fi

# Install the package
echo ""
echo "📦 Installing makemkv-mcp..."
$PYTHON -m pip install --user . 2>/dev/null || $PYTHON -m pip install --break-system-packages --user .

# Generate default config
echo ""
echo "⚙️  Generating default config..."
$PYTHON -m makemkv_mcp.server --init-config

# Detect platform and offer service installation
if [[ "$OSTYPE" == "linux-gnu"* ]]; then
    echo ""
    echo "🐧 Linux detected."
    read -p "Install as systemd service? [y/N] " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        sudo cp systemd/makemkv-mcp.service /etc/systemd/system/
        sudo sed -i "s|{USER}|$USER|g" /etc/systemd/system/makemkv-mcp.service
        sudo sed -i "s|{PYTHON}|$(which $PYTHON)|g" /etc/systemd/system/makemkv-mcp.service
        sudo systemctl daemon-reload
        sudo systemctl enable makemkv-mcp
        sudo systemctl start makemkv-mcp
        echo "✅ Service installed and started"
    fi
elif [[ "$OSTYPE" == "darwin"* ]]; then
    echo ""
    echo "🍎 macOS detected."
    read -p "Install as launchd service? [y/N] " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        PLIST_DIR="$HOME/Library/LaunchAgents"
        mkdir -p "$PLIST_DIR"
        cp launchd/com.hivementality.makemkv-mcp.plist "$PLIST_DIR/"
        sed -i '' "s|{PYTHON}|$(which $PYTHON)|g" "$PLIST_DIR/com.hivementality.makemkv-mcp.plist"
        launchctl load "$PLIST_DIR/com.hivementality.makemkv-mcp.plist"
        echo "✅ Service installed and started"
    fi
fi

echo ""
echo "🎉 Installation complete!"
echo ""
echo "Quick start:"
echo "  # Run with stdio (local):"
echo "  makemkv-mcp"
echo ""
echo "  # Run with HTTP (remote/network):"
echo "  makemkv-mcp --transport streamable_http --port 8099"
echo ""
echo "  # MCP client config (add to claude_desktop_config.json etc.):"
echo "  {"
echo "    \"mcpServers\": {"
echo "      \"makemkv\": {"
echo "        \"url\": \"http://YOUR_IP:8099/mcp\""
echo "      }"
echo "    }"
echo "  }"
```

### `install.ps1` (Windows)

```powershell
Write-Host "🎬 MakeMKV MCP Server Installer" -ForegroundColor Cyan
Write-Host "================================" -ForegroundColor Cyan

# Check Python
$python = $null
foreach ($cmd in @("python3", "python")) {
    try {
        $version = & $cmd -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        $parts = $version -split '\.'
        if ([int]$parts[0] -ge 3 -and [int]$parts[1] -ge 10) {
            $python = $cmd
            Write-Host "✅ Found $cmd ($version)" -ForegroundColor Green
            break
        }
    } catch {}
}

if (-not $python) {
    Write-Host "❌ Python 3.10+ is required. Install from https://python.org" -ForegroundColor Red
    exit 1
}

# Check makemkvcon
$makemkvcon = Get-Command makemkvcon -ErrorAction SilentlyContinue
if ($makemkvcon) {
    Write-Host "✅ Found makemkvcon" -ForegroundColor Green
} else {
    # Check default install location
    $defaultPath = "C:\Program Files (x86)\MakeMKV\makemkvcon64.exe"
    if (Test-Path $defaultPath) {
        Write-Host "✅ Found makemkvcon at $defaultPath" -ForegroundColor Green
        Write-Host "   Consider adding MakeMKV to your PATH" -ForegroundColor Yellow
    } else {
        Write-Host "⚠️  makemkvcon not found. Install MakeMKV from https://www.makemkv.com/" -ForegroundColor Yellow
    }
}

# Install
Write-Host "`n📦 Installing makemkv-mcp..." -ForegroundColor Cyan
& $python -m pip install .

# Generate config
Write-Host "`n⚙️  Generating default config..." -ForegroundColor Cyan
& $python -m makemkv_mcp.server --init-config

# Offer to create scheduled task
$install_service = Read-Host "`nInstall as Windows startup task? [y/N]"
if ($install_service -eq 'y') {
    $action = New-ScheduledTaskAction -Execute (Get-Command $python).Source -Argument "-m makemkv_mcp.server --transport streamable_http"
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0
    Register-ScheduledTask -TaskName "MakeMKV-MCP" -Action $action -Trigger $trigger -Settings $settings -Description "MakeMKV MCP Server"
    Write-Host "✅ Scheduled task created (starts at login)" -ForegroundColor Green
}

Write-Host "`n🎉 Installation complete!" -ForegroundColor Green
Write-Host @"

Quick start:
  # Run with stdio (local):
  makemkv-mcp

  # Run with HTTP (remote/network):
  makemkv-mcp --transport streamable_http --port 8099

  # MCP client config:
  {
    "mcpServers": {
      "makemkv": {
        "url": "http://YOUR_IP:8099/mcp"
      }
    }
  }
"@
```

---

## Docker

### `Dockerfile`

```dockerfile
FROM python:3.12-slim

# Install MakeMKV dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    makemkv-bin \
    makemkv-oss \
    eject \
    && rm -rf /var/lib/apt/lists/*

# Note: On most systems you'll need to install MakeMKV manually.
# This Dockerfile assumes the host handles MakeMKV installation
# and the container accesses the drive via device passthrough.

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .

# Config and data volumes
VOLUME ["/config", "/output"]

ENV MAKEMKV_MCP_CONFIG=/config/config.yaml

EXPOSE 8099

ENTRYPOINT ["makemkv-mcp"]
CMD ["--transport", "streamable_http", "--host", "0.0.0.0", "--port", "8099"]
```

### `docker-compose.yaml`

```yaml
version: "3.8"

services:
  makemkv-mcp:
    build: .
    container_name: makemkv-mcp
    restart: unless-stopped
    ports:
      - "8099:8099"
    volumes:
      - ./config:/config
      - /path/to/output:/output
      # Pass through the optical drive
      - /dev/sr0:/dev/sr0
    devices:
      - /dev/sr0:/dev/sr0
    # Required for optical drive access
    privileged: true
    environment:
      - MAKEMKV_MCP_CONFIG=/config/config.yaml
```

---

## Service Files

### `systemd/makemkv-mcp.service`

```ini
[Unit]
Description=MakeMKV MCP Server
After=network.target

[Service]
Type=simple
User={USER}
ExecStart={PYTHON} -m makemkv_mcp.server --transport streamable_http
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

### `launchd/com.hivementality.makemkv-mcp.plist`

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.hivementality.makemkv-mcp</string>
    <key>ProgramArguments</key>
    <array>
        <string>{PYTHON}</string>
        <string>-m</string>
        <string>makemkv_mcp.server</string>
        <string>--transport</string>
        <string>streamable_http</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/tmp/makemkv-mcp.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/makemkv-mcp.err</string>
</dict>
</plist>
```

---

## README.md

The README should include:

1. **Header** — Logo area, badges (Python version, license, MCP)
2. **What is this?** — One paragraph: MCP server for MakeMKV, lets AI agents rip discs
3. **Features** — Bullet list: scan drives, scan discs, rip titles, full backup, async jobs, auto-rip, Discord/webhook notifications, cross-platform
4. **Quick Start** — Three options: pip install, Docker, from source
5. **Installation** — Detailed sections for Linux, macOS, Windows with prerequisites
6. **Configuration** — Full config.yaml reference with comments
7. **Usage**
   - **With Claude Desktop** — JSON config snippet for stdio
   - **With Hivemind / Remote** — JSON config snippet for HTTP
   - **With Docker** — docker-compose up
8. **MCP Tools Reference** — Table of all 12 tools with descriptions
9. **Auto-Rip Mode** — How to configure and use
10. **Notifications** — Discord webhook setup, generic webhook format
11. **Agent Notifications** — How the tool notifies the agent of events (disc detected, rip complete, etc.)
12. **Example Conversations** — Show what chatting with an agent looks like
    - "What drives do I have?" → agent calls list_drives
    - "What's on the disc?" → agent calls scan_disc
    - "Rip the main movie" → agent calls rip_title
    - "Start auto-ripping" → agent calls monitor start
13. **Development** — How to set up dev env, run tests
14. **API/Protocol** — Brief MCP protocol explanation
15. **License** — MIT

---

## Example Agent Conversation Flow

This illustrates how an LLM agent would use the tools:

```
User: Hey, I just put a disc in. Can you rip it for me?

Agent: Let me check your drives first.
→ calls makemkv_list_drives()
← Drive 0: BD-RE ASUS BW-16D1HT — 💿 Disc loaded: INTERSTELLAR

Agent: I see Interstellar in drive 0. Let me scan it to see what's on the disc.
→ calls makemkv_scan_disc(drive_index=0)
← Disc: Interstellar
   Title 0: Interstellar — 2:49:00 — 42.1 GB — 33 chapters
   Title 1: Special Features — 0:45:12 — 8.2 GB
   Title 2: Trailer — 0:02:30 — 350 MB
   💡 Longest title: Title 0 (2:49:00, 42.1 GB)

Agent: The disc has the main movie (2h49m, 42 GB), special features, and a trailer.
       Want me to rip just the main movie, or everything?

User: Just the main movie.

Agent: Starting the rip now.
→ calls makemkv_rip_title(drive_index=0, title_index=0)
← 🔄 Rip job started!
   Job ID: a3f7c2d1
   Disc: Interstellar
   Title: 0
   Output: ~/makemkv-output/Interstellar/

Agent: The rip is running (job ID: a3f7c2d1). I'll check on it.
→ calls makemkv_job_status(job_id="a3f7c2d1")
← Job a3f7c2d1 🔄
   Status: running
   Progress: 34.2%

[Later, notification arrives via agent callback]
← Event: rip_completed
   Job: a3f7c2d1, Interstellar, 100%, 45 minutes

Agent: Your rip is complete! Interstellar has been saved to
       ~/makemkv-output/Interstellar/title00.mkv (42.1 GB).
       The disc has been ejected. Total time: 45 minutes.
```

---

## Key Implementation Notes

1. **Always use `-r` flag** with makemkvcon for machine-readable output
2. **Always use `--progress=-same`** to get progress on same output stream
3. **Log to stderr** when in stdio transport mode (stdout is for MCP protocol)
4. **Rip operations are async** — create a job, fire-and-forget the actual subprocess, return the job ID immediately
5. **Progress tracking** — parse PRGV lines from makemkvcon output in real-time, update job record
6. **Prevent double-ripping** — check `has_active_job_for_drive()` before starting new rips
7. **Disc fingerprinting** — simple md5 hash to detect when a different disc is inserted
8. **Notification to agent** — this is the key "tool notifies agent" feature. When a rip completes or a disc is detected, the notification system calls registered callbacks. In the MCP context, this means the next time the agent polls (via `makemkv_job_status` or `makemkv_list_jobs`), it will see the updated state. For truly push-based notifications, the MCP protocol's notification mechanism could be used if the client supports it.
9. **Platform eject** — each platform has its own eject mechanism; the platform modules handle this
10. **Config at runtime** — `makemkv_set_config` modifies the in-memory config object but doesn't persist. This lets the agent tweak settings without file writes.

---

## Dependencies (pyproject.toml)

```toml
dependencies = [
    "mcp[cli]>=1.0.0",
    "pydantic>=2.0.0",
    "httpx>=0.25.0",
    "pyyaml>=6.0",
    "aiosqlite>=0.19.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=7.0",
    "pytest-asyncio>=0.21",
    "pytest-cov>=4.0",
    "ruff>=0.1.0",
]
```

---

## License

MIT — see LICENSE file.
