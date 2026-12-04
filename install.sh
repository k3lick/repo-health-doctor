#!/usr/bin/env bash
# repo-health-doctor installer/launcher — Linux, macOS and Termux (bash).
# Usage:
#   bash install.sh              install deps if needed, start in background
#   bash install.sh --foreground start in the foreground instead
#   bash install.sh --start-only skip the install step, just start
set -e
cd "$(dirname "$0")"

say() { printf '%s\n' "$*"; }

is_termux() {
  [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux/files/usr ]
}

find_python() {
  if command -v python3 >/dev/null 2>&1; then
    echo python3
  elif command -v python >/dev/null 2>&1; then
    echo python
  else
    echo ""
  fi
}

install_python() {
  if is_termux; then
    say "Installing Python via pkg (Termux)..."
    pkg update -y && pkg install -y python
  elif command -v apt-get >/dev/null 2>&1; then
    say "Installing Python via apt-get..."
    sudo apt-get update && sudo apt-get install -y python3
  elif command -v brew >/dev/null 2>&1; then
    say "Installing Python via Homebrew..."
    brew install python
  else
    say "Error: Python 3 not found and no supported installer (pkg/apt-get/brew)."
    say "Install Python 3 manually, then re-run: bash install.sh"
    exit 1
  fi
}

FOREGROUND=0
START_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --foreground) FOREGROUND=1 ;;
    --start-only) START_ONLY=1 ;;
  esac
done

PY="$(find_python)"
if [ -z "$PY" ] && [ "$START_ONLY" -eq 0 ]; then
  install_python
  PY="$(find_python)"
fi
if [ -z "$PY" ]; then
  say "Error: Python 3 is required but was not found."
  exit 1
fi

# git is required for audits/fixes
if ! command -v git >/dev/null 2>&1; then
  say "Warning: git not found — audits of git repos will fail until git is installed."
fi

if [ ! -f .env ] && [ -f .env.example ]; then
  cp .env.example .env
  say "Created .env from .env.example (edit it to add an optional AI key)."
fi

PORT="${PORT:-8765}"
# read PORT from .env if present (simple KEY=VALUE, no eval)
if [ -f .env ]; then
  p="$(grep -E '^PORT=' .env | tail -n 1 | cut -d= -f2- | tr -d '[:space:]')"
  [ -n "$p" ] && PORT="$p"
fi

if [ "$FOREGROUND" -eq 1 ]; then
  say "Starting repo-health-doctor on http://127.0.0.1:$PORT (foreground, Ctrl+C to stop)"
  exec "$PY" server.py
fi

# stop any previous instance we started
if [ -f .doctor.pid ]; then
  old="$(cat .doctor.pid 2>/dev/null || true)"
  [ -n "$old" ] && kill "$old" 2>/dev/null || true
  rm -f .doctor.pid
fi

nohup "$PY" server.py >> .doctor.log 2>&1 &
echo $! > .doctor.pid
say "Started (PID $(cat .doctor.pid)). Waiting for health check..."
for i in 1 2 3 4 5 6 7 8 9 10; do
  if command -v curl >/dev/null 2>&1 && curl -fs "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1; then
    say "Server is up. Dashboard: http://127.0.0.1:$PORT"
    say "Stop it with: bash stop.sh"
    exit 0
  fi
  sleep 1
done
say "Server did not answer the health check yet — see .doctor.log"
exit 1
