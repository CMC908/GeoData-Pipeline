#!/usr/bin/env bash
# GeoData Pipeline setup for Linux and macOS.
#   ./setup_linux.sh            # create .venv and install dependencies
#   ./setup_linux.sh --dev      # also install test/lint tools
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for c in python3.12 python3.13 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
      PY="$c"; break
    fi
  done
fi
[ -n "$PY" ] || { echo "Python 3.11+ not found. Install it (e.g. sudo apt install python3.12 python3.12-venv)."; exit 1; }
echo "Using $($PY --version)"

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
if [ "${1:-}" = "--dev" ]; then
  .venv/bin/pip install -r requirements-dev.txt
else
  .venv/bin/pip install -r requirements.txt
fi
[ -f .env ] || { cp .env.example .env; echo "Created .env from .env.example - edit the database settings."; }
.venv/bin/python scripts/verify_installation.py || true
echo
echo "Next: ./run_linux.sh pipeline   (or: ./run_linux.sh dashboard)"
