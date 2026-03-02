# makemkv-mcp

MCP server wrapping MakeMKV disc ripping capabilities. Lets AI agents scan drives, scan discs, rip titles, perform full backups, and manage auto-rip — all through the Model Context Protocol.

## Features

- Scan optical drives and detect loaded discs
- Scan disc contents (titles, streams, durations, sizes)
- Rip individual titles or all titles as async background jobs
- Full disc backup
- Persistent job queue with progress tracking
- Auto-rip daemon with configurable strategies (longest, all, min_duration)
- Discord and generic webhook notifications
- Cross-platform support (Linux, macOS, Windows)
- Runs over stdio (local) or Streamable HTTP (network)

## Quick Start

```bash
# Install
pip install .

# Run with stdio (local)
makemkv-mcp

# Run with HTTP (remote/network)
makemkv-mcp --transport streamable_http --port 8099
```

## MCP Client Configuration

```json
{
  "mcpServers": {
    "makemkv": {
      "url": "http://YOUR_IP:8099/mcp"
    }
  }
}
```

## Configuration

Copy `config.example.yaml` and customize:

```bash
makemkv-mcp --init-config
```

## Development

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT
