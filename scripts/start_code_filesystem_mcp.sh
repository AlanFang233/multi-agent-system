#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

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
    --confine-roots "$TARGET"
fi

# Pin CWD and confine roots strictly to mcp_workspace so agents cannot inspect
# or edit host source code (src/, tests/, config/, .env).
mkdir -p "$ROOT/mcp_workspace/sandboxes"
cd "$ROOT/mcp_workspace"
exec npx -y \
  @modelcontextprotocol/server-filesystem@2.3.0 \
  --confine-roots \
  "$ROOT/mcp_workspace"
