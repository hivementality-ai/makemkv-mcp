Write-Host "MakeMKV MCP Server Installer" -ForegroundColor Cyan
Write-Host "================================" -ForegroundColor Cyan

# Check Python
$python = $null
foreach ($cmd in @("python3", "python")) {
    try {
        $version = & $cmd -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        $parts = $version -split '\.'
        if ([int]$parts[0] -ge 3 -and [int]$parts[1] -ge 10) {
            $python = $cmd
            Write-Host "Found $cmd ($version)" -ForegroundColor Green
            break
        }
    } catch {}
}

if (-not $python) {
    Write-Host "Python 3.10+ is required. Install from https://python.org" -ForegroundColor Red
    exit 1
}

# Check makemkvcon
$makemkvcon = Get-Command makemkvcon -ErrorAction SilentlyContinue
if ($makemkvcon) {
    Write-Host "Found makemkvcon" -ForegroundColor Green
} else {
    # Check default install location
    $defaultPath = "C:\Program Files (x86)\MakeMKV\makemkvcon64.exe"
    if (Test-Path $defaultPath) {
        Write-Host "Found makemkvcon at $defaultPath" -ForegroundColor Green
        Write-Host "   Consider adding MakeMKV to your PATH" -ForegroundColor Yellow
    } else {
        Write-Host "makemkvcon not found. Install MakeMKV from https://www.makemkv.com/" -ForegroundColor Yellow
    }
}

# Install
Write-Host "`nInstalling makemkv-mcp..." -ForegroundColor Cyan
& $python -m pip install .

# Generate config
Write-Host "`nGenerating default config..." -ForegroundColor Cyan
& $python -m makemkv_mcp.server --init-config

# Offer to create scheduled task
$install_service = Read-Host "`nInstall as Windows startup task? [y/N]"
if ($install_service -eq 'y') {
    $action = New-ScheduledTaskAction -Execute (Get-Command $python).Source -Argument "-m makemkv_mcp.server --transport streamable_http"
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0
    Register-ScheduledTask -TaskName "MakeMKV-MCP" -Action $action -Trigger $trigger -Settings $settings -Description "MakeMKV MCP Server"
    Write-Host "Scheduled task created (starts at login)" -ForegroundColor Green
}

Write-Host "`nInstallation complete!" -ForegroundColor Green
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
