#!/usr/bin/env bash
# Install the CARLA Python client into a venv in WSL.
# Default: CARLA 0.9.16 (UE4, ~20 GB) -> plain pip install (PyPI wheels for Python 3.10-3.12, glibc >= 2.31).
#   scripts/install_carla_client.sh
# CARLA 1.0 (UE5, ~130 GB): CARLA_VERSION=1.0 scripts/install_carla_client.sh /mnt/d/CARLA/CARLA_1.0
# PyPI stops at 0.9.16, so the wheel comes from a CARLA 1.0 package. Order of attempts:
#   1. a Linux wheel inside the Windows package (if CARLA ships one there)
#   2. stream the Linux package and extract only the wheel for this Python (downloads the whole archive once,
#      but stores only the wheel)
#   scripts/install_carla_client.sh [/mnt/d/CARLA/CARLA_1.0]
set -euo pipefail
WINPKG="${1:-/mnt/d/CARLA/CARLA_1.0}"
cd "$(dirname "$0")/.."
PY=${PY:-python3}
if [ ! -d .venv ]; then $PY -m venv .venv; fi
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.txt
if [ "${CARLA_VERSION:-0.9.16}" != "1.0" ]; then
  pip install "carla==${CARLA_VERSION:-0.9.16}" || { echo "No wheel for this Python. Use Python 3.10-3.12, e.g. PY=python3.12 scripts/install_carla_client.sh"; exit 1; }
  python -c "import carla; print('carla client', carla.Client('localhost', 2000).get_client_version())"
  echo "Done. Activate with: . .venv/bin/activate"; exit 0
fi
TAG="cp$(python -c 'import sys;print(f"{sys.version_info[0]}{sys.version_info[1]}")')"
echo "Python tag: $TAG"
mkdir -p carla_client
WHL=$(ls "$WINPKG"/PythonAPI/carla/dist/carla-*"$TAG"*manylinux*.whl 2>/dev/null | head -1 || true)
if [ -z "$WHL" ]; then
  echo "No Linux wheel in the Windows package; extracting it from the Linux package (large download) ..."
  curl -L https://downloads.carlasim.com/Linux/CARLA_1.0.tar.gz \
    | tar -xz -C carla_client --wildcards --no-anchored "*PythonAPI/carla/dist/carla-*${TAG}*manylinux*.whl" "*PythonAPI/carla/agents/*" || true
  WHL=$(find carla_client -name "carla-*${TAG}*manylinux*.whl" | head -1)
fi
if [ -z "$WHL" ]; then
  echo "Could not find a CARLA 1.0 wheel for $TAG. Python 3.10-3.15 are supported; try PY=python3.12."; exit 1
fi
pip install --force-reinstall "$WHL"
python -c "import carla; print('carla client', carla.Client('localhost', 2000).get_client_version())"
echo "Done. Activate with: . .venv/bin/activate"
