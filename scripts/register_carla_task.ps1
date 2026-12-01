# One-time: register a Scheduled Task that starts CARLA inside your logged-in desktop session.
# Needed when CARLA started from an SSH session cannot use the GPU. Run once in an elevated PowerShell
# while logged in on the server (e.g. via Remote Desktop):
#   powershell -ExecutionPolicy Bypass -File scripts\register_carla_task.ps1 -CarlaRoot D:\CARLA\CARLA_0.9.16
# Then from SSH/WSL:  schtasks.exe /run /tn AutoDriveCarla
param([string]$CarlaRoot = "D:\CARLA\CARLA_0.9.16")
$script = Join-Path $PSScriptRoot "start_carla.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-ExecutionPolicy Bypass -File `"$script`" -CarlaRoot `"$CarlaRoot`""
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "AutoDriveCarla" -Action $action -Principal $principal -Force
Write-Host "Registered. Start it with: schtasks /run /tn AutoDriveCarla  (you must stay logged in on the desktop)"
