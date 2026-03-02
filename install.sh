#!/usr/bin/env bash
set -euo pipefail

echo "MakeMKV MCP Server Installer"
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
    echo "Python 3.10+ is required. Please install Python first."
    exit 1
fi
echo "Found $PYTHON ($version)"

# Check for makemkvcon
if command -v makemkvcon &>/dev/null; then
    echo "Found makemkvcon"
else
    echo "makemkvcon not found in PATH."
    echo "   Install MakeMKV from https://www.makemkv.com/"
    echo "   The server will still install but commands will fail until makemkvcon is available."
fi

# Install the package
echo ""
echo "Installing makemkv-mcp..."
$PYTHON -m pip install --user . 2>/dev/null || $PYTHON -m pip install --break-system-packages --user .

# Generate default config
echo ""
echo "Generating default config..."
$PYTHON -m makemkv_mcp.server --init-config

# Detect platform and offer service installation
if [[ "$OSTYPE" == "linux-gnu"* ]]; then
    echo ""
    echo "Linux detected."
    read -p "Install as systemd service? [y/N] " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        sudo cp systemd/makemkv-mcp.service /etc/systemd/system/
        sudo sed -i "s|{USER}|$USER|g" /etc/systemd/system/makemkv-mcp.service
        sudo sed -i "s|{PYTHON}|$(which $PYTHON)|g" /etc/systemd/system/makemkv-mcp.service
        sudo systemctl daemon-reload
        sudo systemctl enable makemkv-mcp
        sudo systemctl start makemkv-mcp
        echo "Service installed and started"
    fi
elif [[ "$OSTYPE" == "darwin"* ]]; then
    echo ""
    echo "macOS detected."
    read -p "Install as launchd service? [y/N] " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        PLIST_DIR="$HOME/Library/LaunchAgents"
        mkdir -p "$PLIST_DIR"
        cp launchd/com.hivementality.makemkv-mcp.plist "$PLIST_DIR/"
        sed -i '' "s|{PYTHON}|$(which $PYTHON)|g" "$PLIST_DIR/com.hivementality.makemkv-mcp.plist"
        launchctl load "$PLIST_DIR/com.hivementality.makemkv-mcp.plist"
        echo "Service installed and started"
    fi
fi

echo ""
echo "Installation complete!"
echo ""
echo "Quick start:"
echo "  # Run with stdio (local):"
echo "  makemkv-mcp"
echo ""
echo "  # Run with HTTP (remote/network):"
echo "  makemkv-mcp --transport streamable_http --port 8099"
echo ""
echo "  # MCP client config (add to claude_desktop_config.json etc.):"
echo '  {'
echo '    "mcpServers": {'
echo '      "makemkv": {'
echo '        "url": "http://YOUR_IP:8099/mcp"'
echo '      }'
echo '    }'
echo '  }'
