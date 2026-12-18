#!/usr/bin/env bash
# Lite demo entry: start the Coordinator (workers are created per Group).
#
#   bash scripts/demo_start.sh          # mock LLM (offline; flow tests only)
#   bash scripts/demo_start.sh --real   # real HKGAI model from .env.hkgai.bak
#
# PowerShell (Windows side):
#   wsl.exe -d Ubuntu -- bash -lc "cd ~/projects/multi-agent-system && bash scripts/demo_start.sh --real"
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODE="--mock"
if [[ "${1:-}" == "--real" ]]; then
  exec .venv/bin/python scripts/demo_web_server.py --port 8000
fi

exec bash scripts/start_coordinator.sh $MODE
