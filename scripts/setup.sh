#!/usr/bin/env bash
# One-time setup for AI Trust Hub: installs the Python environment, creates your .env, and builds the demo database
# from the mock data that ships with the project. Safe to run again. No keys are needed or included.
#
#   scripts/setup.sh              install everything the app needs
#   scripts/setup.sh --e2e        also install the Chromium browser used by the browser tests
#   scripts/setup.sh --no-tracing skip the Langfuse client (you will not use Langfuse)
set -euo pipefail
cd "$(dirname "$0")/.."

e2e=0
tracing=1
for arg in "$@"; do
  case "$arg" in
    --e2e) e2e=1 ;;
    --no-tracing) tracing=0 ;;
    -h | --help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
  esac
done

step() { printf '\n==> %s\n' "$*"; }

if ! command -v uv >/dev/null 2>&1; then
  cat >&2 <<'EOF'
uv is not installed. It manages Python and the dependencies for this project.
Install it, open a new terminal, and run this script again:

  macOS / Linux:  curl -LsSf https://astral.sh/uv/install.sh | sh
  macOS (Homebrew): brew install uv
  More options:   https://docs.astral.sh/uv/getting-started/installation/
EOF
  exit 1
fi

step "Installing dependencies (Python 3.11 or newer; uv downloads one if you do not have it)"
if [ "$tracing" = 1 ]; then uv sync --extra tracing; else uv sync; fi

if [ ! -f .env ]; then
  cp .env.example .env
  step "Created .env from .env.example. It has no keys: add your own only if you want live AI or Langfuse (see README)"
else
  step ".env already exists: left as it is"
fi

step "Building the demo database from the bundled mock data"
uv run python -m gate --offline demo-reset

if [ "$e2e" = 1 ]; then
  step "Installing the Chromium browser for the browser tests"
  uv run playwright install chromium
fi

cat <<'EOF'

Setup is done. Next:

  scripts/run.sh        start the app, then open http://localhost:8501
  scripts/test.sh       run the automated tests
  README.md             what the project is, and how to add your own OpenAI and Langfuse keys
EOF
