#!/usr/bin/env bash
# Build the zip to send to the evaluator. It holds only what git tracks, so your .env and keys, the .venv, the databases,
# the logs and any local notes are left out by construction. The files are scanned for anything that looks like a real key.
#
#   scripts/make-share-zip.sh                    writes dist/ai-trust-hub.zip from the last commit
#   scripts/make-share-zip.sh DOC.md demo_video  also adds files or folders that git does not track (a document, the demo video)
set -euo pipefail
cd "$(dirname "$0")/.."

for tool in git zip unzip; do
  command -v "$tool" >/dev/null 2>&1 || { echo "$tool is needed but not installed." >&2; exit 1; }
done

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "You have uncommitted changes to tracked files. The zip holds the last commit only: commit first." >&2
  exit 1
fi

# Real-looking keys only: OpenAI keys, Langfuse keys (a UUID after the prefix), or a long value typed after OPENAI_API_KEY= / LANGFUSE_*_KEY= (placeholders such as your-key are short).
pattern='sk-(proj|svcacct|admin)-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{40,}|[ps]k-lf-[0-9a-f]{8}-[0-9a-f]{4}-|OPENAI_API_KEY=[A-Za-z0-9_-]{20,}|LANGFUSE_(PUBLIC|SECRET)_KEY=[A-Za-z0-9_-]{20,}'
if git grep -nIE "$pattern" HEAD -- . ':!scripts/make-share-zip.sh'; then
  echo "Something above looks like a real key. Remove it from the repository before sharing." >&2
  exit 1
fi
for extra in "$@"; do
  [ -e "$extra" ] || { echo "Not found: $extra" >&2; exit 1; }
  if grep -rIEn "$pattern" "$extra"; then
    echo "Something in $extra looks like a real key. Remove it before sharing." >&2
    exit 1
  fi
done

out="$PWD/dist/ai-trust-hub.zip"
mkdir -p dist
rm -f "$out"
git archive --format=zip --prefix=ai-trust-hub/ -o "$out" HEAD

if [ "$#" -gt 0 ]; then
  stage="$(mktemp -d)"
  trap 'rm -rf "$stage"' EXIT
  for extra in "$@"; do
    mkdir -p "$stage/ai-trust-hub/$(dirname "$extra")"
    cp -R "$extra" "$stage/ai-trust-hub/$extra"
  done
  (cd "$stage" && zip -rqg "$out" ai-trust-hub)
fi

# A last look inside the zip for things that must never ship.
if unzip -Z1 "$out" | grep -E '(^|/)(\.env|\.venv|\.claude|\.git)(/|$)|\.(db|log)$|(^|/)__pycache__/'; then
  echo "The zip contains files that should not be shared (listed above)." >&2
  rm -f "$out"
  exit 1
fi

echo "Wrote $out ($(du -h "$out" | cut -f1), $(unzip -Z1 "$out" | grep -vc '/$') files). Top level:"
unzip -Z1 "$out" | cut -d/ -f2 | sort -u | sed '/^$/d; s/^/  /'
echo "It holds no keys: the evaluator adds their own to .env (see README.md)."
