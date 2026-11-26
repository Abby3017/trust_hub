#!/usr/bin/env bash
# Start the AI Trust Hub app (Builder and Manager views in one page).
#
#   scripts/run.sh                 http://localhost:8501, offline: no key needed, runs on the bundled mock data
#   scripts/run.sh --port 8600     another port
#   scripts/run.sh --live          make real OpenAI calls from the browser too (needs OPENAI_API_KEY in .env)
#   scripts/run.sh --reset         rebuild the demo database first (the app also has a "Reset demo data" button)
set -euo pipefail
cd "$(dirname "$0")/.."

port=8501
live=0
reset=0
while [ $# -gt 0 ]; do
  case "$1" in
    --port) port="${2:?--port needs a number}"; shift 2 ;;
    --live) live=1; shift ;;
    --reset) reset=1; shift ;;
    -h | --help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
  esac
done

if [ ! -d .venv ]; then
  echo "The environment is not set up yet. Run: scripts/setup.sh" >&2
  exit 1
fi

if [ "$reset" = 1 ]; then uv run python -m gate --offline demo-reset; fi

if [ "$live" = 1 ]; then
  export GATE_UI_LIVE=1
  echo "Live mode: the app will call OpenAI when OPENAI_API_KEY is set in .env (it falls back to the cache and the mock if not)."
fi

exec uv run streamlit run src/gate/ui.py --server.port "$port"
