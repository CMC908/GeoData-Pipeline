#!/usr/bin/env bash
# GeoData Pipeline launcher for Linux and macOS.
#   ./run_linux.sh dashboard          Streamlit app on http://localhost:8501
#   ./run_linux.sh pipeline [args]    run the master pipeline (args passed through, e.g. --no-db)
#   ./run_linux.sh init-db            create the database and apply migrations
#   ./run_linux.sh download           download / refresh the source datasets
#   ./run_linux.sh benchmark          run the benchmarks
#   ./run_linux.sh test               run the test suite
#   ./run_linux.sh verify             check the installation
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python
[ -x "$PY" ] || { echo "Run ./setup_linux.sh first."; exit 1; }
cmd="${1:-dashboard}"; shift || true
case "$cmd" in
  dashboard) exec "$PY" -m streamlit run app.py --server.port "${PORT:-8501}" --browser.gatherUsageStats false "$@" ;;
  pipeline)  exec "$PY" scripts/run_pipeline.py "$@" ;;
  init-db)   exec "$PY" scripts/initialize_database.py "$@" ;;
  download)  exec "$PY" scripts/download_datasets.py "$@" ;;
  benchmark) exec "$PY" scripts/benchmark_pipeline.py "$@" ;;
  validate)  exec "$PY" scripts/validate_outputs.py "$@" ;;
  test)      exec "$PY" -m pytest "$@" ;;
  verify)    exec "$PY" scripts/verify_installation.py ;;
  *) echo "Unknown command: $cmd"; sed -n '2,10p' "$0"; exit 1 ;;
esac
