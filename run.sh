#!/usr/bin/env bash
# Compatibility entrypoint: `./run.sh <command> [args...]`
# Uses the conda env `aisystem` when available, otherwise the current python.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

if command -v conda >/dev/null 2>&1; then
  exec conda run --no-capture-output -n aisystem python -m paper_crawler "$@"
fi

exec python3 -m paper_crawler "$@"
