#!/usr/bin/env bash
# Stop the repo-health-doctor server started by install.sh.
set -e
cd "$(dirname "$0")"
if [ -f .doctor.pid ]; then
  pid="$(cat .doctor.pid 2>/dev/null || true)"
  if [ -n "$pid" ] && kill "$pid" 2>/dev/null; then
    echo "Stopped repo-health-doctor (PID $pid)."
  else
    echo "No running server found for PID ${pid:-?}."
  fi
  rm -f .doctor.pid
else
  echo "No .doctor.pid found — server is not running (or was started in the foreground)."
fi
