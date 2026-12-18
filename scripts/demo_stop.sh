#!/usr/bin/env bash
# Stop only the real Web Demo started by demo_start.sh --real.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pid_file="$root/data/demo_web/server.pid"
if [[ ! -f "$pid_file" ]]; then
  echo "No Web Demo PID file; nothing to stop."
  exit 0
fi
pid="$(cat "$pid_file")"
if [[ ! "$pid" =~ ^[0-9]+$ ]] || [[ ! -r "/proc/$pid/cmdline" ]]; then
  rm -f -- "$pid_file"
  echo "Removed a stale Web Demo PID file."
  exit 0
fi
cmdline="$(tr '\0' ' ' < "/proc/$pid/cmdline")"
if [[ "$cmdline" != *"scripts/demo_web_server.py"* ]]; then
  echo "PID $pid does not belong to the Web Demo; no process stopped." >&2
  exit 1
fi
kill -TERM "$pid"
if [[ -f "$pid_file" ]] && [[ "$(cat "$pid_file")" == "$pid" ]]; then
  rm -f -- "$pid_file"
fi
echo "Stopped Web Demo coordinator (PID $pid)."
