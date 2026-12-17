#!/usr/bin/env bash
# Stop everything the lite demo started: Coordinator, all dynamic Group
# agents, and the mock LLM server. Safe to run when nothing is up.
#
#   bash scripts/demo_stop.sh
#
# PowerShell (Windows side):
#   wsl.exe -d Ubuntu -- bash -lc "cd ~/projects/multi-agent-system && bash scripts/demo_stop.sh"
set -uo pipefail

killed=0

# Coordinator (uvicorn on :8000)
for pid in $(pgrep -f "agent_ecosystem.coordinator" 2>/dev/null); do
  kill "$pid" 2>/dev/null && { echo "stopped coordinator (pid=$pid)"; killed=1; }
done

# Dynamic group agents (--group-id ...) and legacy agents (--name ...)
for pid in $(pgrep -f "agent_ecosystem.a2a_server" 2>/dev/null); do
  kill "$pid" 2>/dev/null && { echo "stopped a2a agent (pid=$pid)"; killed=1; }
done

# Mock LLM server
for pid in $(pgrep -f "mock_llm_server.py" 2>/dev/null); do
  kill "$pid" 2>/dev/null && { echo "stopped mock LLM (pid=$pid)"; killed=1; }
done

# MCP calculator daemon (legacy mode only)
for pid in $(pgrep -f "agent_ecosystem.mcp_calculator" 2>/dev/null); do
  kill "$pid" 2>/dev/null && { echo "stopped calculator (pid=$pid)"; killed=1; }
done

if [[ "$killed" == 0 ]]; then
  echo "nothing was running."
else
  echo "all demo services stopped."
fi
