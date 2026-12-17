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
  MODE=""
  if [[ ! -f .env.hkgai.bak ]]; then
    echo "Missing .env.hkgai.bak (real-model credentials)." >&2
    exit 1
  fi
  # Env vars override .env (pydantic-settings precedence); key is never printed.
  while IFS='=' read -r k v; do
    case "$k" in ''|\#*) continue ;; OPENAI_*) ;; *) continue ;; esac
    v="$(printf '%s' "$v" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    export "$k=$v"
  done < .env.hkgai.bak
  echo "LLM backend: ${OPENAI_BASE_URL} model=${OPENAI_MODEL} (key loaded, not shown)"
fi

exec bash scripts/start_coordinator.sh $MODE
