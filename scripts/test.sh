#!/usr/bin/env bash
# Run the automated tests. They never use a real key, a real Langfuse or the network.
#
#   scripts/test.sh          the unit tests (about 10 seconds)
#   scripts/test.sh --e2e    also the browser tests: they start the real app and click through it
#                            (needs: scripts/setup.sh --e2e once; takes a few minutes)
set -euo pipefail
cd "$(dirname "$0")/.."

e2e=0
for arg in "$@"; do
  case "$arg" in
    --e2e) e2e=1 ;;
    -h | --help) sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
  esac
done

if [ ! -d .venv ]; then
  echo "The environment is not set up yet. Run: scripts/setup.sh" >&2
  exit 1
fi

uv run pytest -q
if [ "$e2e" = 1 ]; then uv run pytest -q -m e2e; fi
