# Run the Verifier whenever you are logged in to Windows, with no console window.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_verifier_task.ps1            # install and start now
#   powershell -ExecutionPolicy Bypass -File scripts\install_verifier_task.ps1 -Uninstall # stop and remove
#
# Creates a scheduled task "Present Verifier" for the current user. It starts at
# logon, runs scripts/keep_verifier_running.py with the project's .venv
# (pythonw.exe, so no window), has no time limit, keeps going on battery, and
# Windows restarts it up to 3 times a minute apart if the supervisor itself dies.
# Logs: logs\verifier-always-on.log. It only runs while the PC is on and awake;
# for 24/7 see docs/DEPLOY.md, "Always on".
param([switch]$Uninstall)

$ErrorActionPreference = "Stop"
$TaskName = "Present Verifier"
$Root = Split-Path -Parent $PSScriptRoot

if ($Uninstall) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed the '$TaskName' task. A Verifier started by it stops with it."
    exit 0
}

$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $Pythonw)) { throw "No $Pythonw. Create the venv first (see README.md)." }
if (-not (Test-Path (Join-Path $Root ".env"))) { throw "No .env in $Root. The Verifier needs VERIFIER_SEED and AGENTVERSE_API_KEY." }

$Action = New-ScheduledTaskAction -Execute $Pythonw -Argument "scripts\keep_verifier_running.py" -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Description "Keeps the Present Verifier agent online on ASI:One (mailbox mode)." -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Output "Installed and started '$TaskName'. Log: $Root\logs\verifier-always-on.log"
