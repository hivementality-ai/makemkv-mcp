# Windows Service Installer for MakeMKV MCP
# Uses NSSM (Non-Sucking Service Manager) or native scheduled task

param(
    [string]$PythonPath = "python",
    [switch]$UseNSSM
)

$ServiceName = "MakeMKV-MCP"

if ($UseNSSM) {
    # Check for NSSM
    $nssm = Get-Command nssm -ErrorAction SilentlyContinue
    if (-not $nssm) {
        Write-Host "NSSM not found. Install from https://nssm.cc/ or use -UseNSSM:$false" -ForegroundColor Red
        exit 1
    }

    & nssm install $ServiceName $PythonPath "-m makemkv_mcp.server --transport streamable_http"
    & nssm set $ServiceName Description "MakeMKV MCP Server"
    & nssm set $ServiceName Start SERVICE_AUTO_START
    & nssm start $ServiceName
    Write-Host "Service installed via NSSM" -ForegroundColor Green
} else {
    # Use scheduled task
    $action = New-ScheduledTaskAction -Execute $PythonPath -Argument "-m makemkv_mcp.server --transport streamable_http"
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0
    Register-ScheduledTask -TaskName $ServiceName -Action $action -Trigger $trigger -Settings $settings -Description "MakeMKV MCP Server"
    Write-Host "Scheduled task '$ServiceName' created" -ForegroundColor Green
}
