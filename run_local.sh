#!/usr/bin/env sh
# Start QuantPulse India on macOS / Linux / VM. First run creates .venv and installs packages.
#   ./run_local.sh                 (opens the browser when a desktop is available)
#   ./run_local.sh --no-browser
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  exec python3 run.py "$@"
elif command -v python >/dev/null 2>&1; then
  exec python run.py "$@"
else
  echo "Python 3.10+ not found. Install it (macOS: brew install python  |  Ubuntu: sudo apt install python3 python3-venv)."
  exit 1
fi
