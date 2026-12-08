# Runs the web app and the API in the background on Windows Server, and starts them again after every reboot.
# Uses Windows Task Scheduler, so nothing extra has to be installed.
#
# Run in PowerShell as Administrator, from the app folder:
#   powershell -ExecutionPolicy Bypass -File windows\install_service.ps1
#   powershell -ExecutionPolicy Bypass -File windows\install_service.ps1 -AppPort 8501 -ApiPort 8000 -OpenFirewall
#   powershell -ExecutionPolicy Bypass -File windows\install_service.ps1 -Remove
param(
    [int]$AppPort = 8501,
    [int]$ApiPort = 8000,
    [switch]$NoApi,
    [switch]$OpenFirewall,
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$tasks = @(
    @{ Name = "TrialDesignBuilder-App"; Script = "run_app.bat"; Port = $AppPort; Log = "app.log" }
)
if (-not $NoApi) { $tasks += @{ Name = "TrialDesignBuilder-API"; Script = "run_api.bat"; Port = $ApiPort; Log = "api.log" } }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw "Run PowerShell as Administrator." }

if ($Remove) {
    foreach ($t in @("TrialDesignBuilder-App", "TrialDesignBuilder-API")) {
        if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $t -Confirm:$false
            Write-Host "Removed $t"
        }
        Get-NetFirewallRule -DisplayName $t -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    }
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object { $_.ExecutablePath -like "$root\.venv\*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    return
}

if (-not (Test-Path "$root\.venv\Scripts\python.exe")) { throw "Run setup.bat first." }
New-Item -ItemType Directory -Force -Path "$root\output\logs" | Out-Null

foreach ($t in $tasks) {
    $cmd = "/c `"`"$root\$($t.Script)`" $($t.Port) >> `"$root\output\logs\$($t.Log)`" 2>&1`""
    $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $cmd -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $t.Name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    Start-ScheduledTask -TaskName $t.Name
    Write-Host "Started $($t.Name) on port $($t.Port). Log: $root\output\logs\$($t.Log)"
    if ($OpenFirewall) {
        Get-NetFirewallRule -DisplayName $t.Name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        New-NetFirewallRule -DisplayName $t.Name -Direction Inbound -Protocol TCP -LocalPort $t.Port -Action Allow | Out-Null
        Write-Host "Opened TCP port $($t.Port) in Windows Firewall."
    }
}
Write-Host ""
Write-Host "Web app: http://localhost:$AppPort   (from another computer: http://$($env:COMPUTERNAME):$AppPort)"
if (-not $NoApi) { Write-Host "API docs: http://localhost:$ApiPort/docs" }
Write-Host "They start automatically after a reboot. To stop and remove them: windows\install_service.ps1 -Remove"
