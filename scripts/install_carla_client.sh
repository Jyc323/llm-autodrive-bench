#!/usr/bin/env bash
# Install this project and the CARLA 0.9.16 Python client into .venv (Linux or WSL).
# PyPI has carla==0.9.16 wheels for Python 3.10-3.12 (glibc >= 2.31).
#   scripts/install_carla_client.sh            # uses python3
#   PY=python3.12 scripts/install_carla_client.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-python3}
if [ ! -d .venv ]; then $PY -m venv .venv; fi
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.txt
pip install "carla==0.9.16" || { echo "No carla wheel for this Python. Use Python 3.10-3.12, e.g. PY=python3.12 $0"; exit 1; }
python -c "import carla; print('carla client', carla.Client('localhost', 2000).get_client_version())"
echo "Done. Activate with: . .venv/bin/activate"
