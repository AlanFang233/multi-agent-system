#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Prefer nvm-managed Node 24 when available; otherwise use node/npx on PATH.
export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
if [[ -s "$NVM_DIR/nvm.sh" ]]; then
  # shellcheck disable=SC1091
  source "$NVM_DIR/nvm.sh"
  nvm use 24 >/dev/null 2>&1 || true
fi
command -v npx >/dev/null 2>&1 || { echo "npx not found: install Node.js 24" >&2; exit 1; }

PYTHON="$ROOT/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="$(command -v python3 || command -v python)"
fi

if [[ -n "${MAS_FILESYSTEM_ROOT:-}" ]]; then
  TARGET="$("$PYTHON" -m agent_ecosystem.mcp_isolation validate-fs "$MAS_FILESYSTEM_ROOT")"
  cd "$TARGET"
  exec npx -y @modelcontextprotocol/server-filesystem@2.3.0 \
    --read-only --confine-roots "$TARGET"
fi

# Default read-only workspace excludes mcp_workspace/sandboxes/ (per-group
# memory DBs, logs, manifests) and confines strictly to shared/.
DEFAULT_ROOT="$ROOT/mcp_workspace/shared"
mkdir -p "$DEFAULT_ROOT"
cd "$DEFAULT_ROOT"
exec npx -y \
  @modelcontextprotocol/server-filesystem@2.3.0 \
  --read-only \
  --confine-roots \
  "$DEFAULT_ROOT"
