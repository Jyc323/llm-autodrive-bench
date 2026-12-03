#!/usr/bin/env bash
# Start the Windows CARLA server from WSL (e.g. over SSH), then wait for port 2000.
#   scripts/start_carla_from_wsl.sh [task|direct] [CARLA_ROOT_WINDOWS]
# task   : run the Scheduled Task (see register_carla_task.ps1) - works when you are logged in on the desktop
# direct : start it straight from this session via WSL interop (try this first)
set -euo pipefail
MODE="${1:-direct}"
ROOT="${2:-D:\\CARLA\\CARLA_0.9.16}"
HERE="$(cd "$(dirname "$0")" && pwd)"
# Over SSH, WSL often lacks the Windows folders in PATH: fall back to the full paths
PS="$(command -v powershell.exe || echo /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe)"
SCHTASKS="$(command -v schtasks.exe || echo /mnt/c/Windows/System32/schtasks.exe)"
if [ "$MODE" = "task" ]; then
  "$SCHTASKS" /run /tn AutoDriveCarla
else
  WINSCRIPT="$(wslpath -w "$HERE/start_carla.ps1")"
  "$PS" -ExecutionPolicy Bypass -File "$WINSCRIPT" -CarlaRoot "$ROOT"
fi
echo -n "Waiting for CARLA on localhost:2000 "
for i in $(seq 1 90); do
  if (echo > /dev/tcp/127.0.0.1/2000) 2>/dev/null; then echo " up."; exit 0; fi
  echo -n "."; sleep 2
done
echo " not reachable. Check: is CarlaUnreal running in Task Manager? Is .wslconfig networkingMode=mirrored? Firewall?"
exit 1
