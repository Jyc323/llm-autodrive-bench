# Start the CARLA server on Windows (run in PowerShell on the machine with the GPU).
#   powershell -ExecutionPolicy Bypass -File scripts\start_carla.ps1 [-CarlaRoot D:\CARLA\CARLA_0.9.16] [-Window]
param(
  [string]$CarlaRoot = "D:\CARLA\CARLA_0.9.16",
  [int]$Port = 2000,
  [string]$Quality = "Epic",
  [switch]$Window   # show a window instead of rendering off-screen
)
$exe = Get-ChildItem -Path $CarlaRoot -Filter "Carla*.exe" -File | Select-Object -First 1
if (-not $exe) { Write-Error "No Carla*.exe in $CarlaRoot"; exit 1 }
$argList = @("-carla-rpc-port=$Port", "-quality-level=$Quality", "-nosound")
if (-not $Window) { $argList += "-RenderOffScreen" }
Write-Host "Starting $($exe.FullName) $argList"
Start-Process -FilePath $exe.FullName -ArgumentList $argList -WorkingDirectory $CarlaRoot
