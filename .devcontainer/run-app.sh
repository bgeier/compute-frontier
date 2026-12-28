#!/usr/bin/env bash
# Starts the Compute Frontier engine (:8088) and the Osiris UI with the atlas (:3000) in this container.
set -euo pipefail

cd "$(dirname "$0")/.."

uv run python -m engine.run &
engine=$!

# Osiris: a production build for fast page loads, or OSIRIS_MODE=dev for instant reloads
# while editing integrations/osiris. The build is skipped when no source file changed.
osiris() {
  cd vendor/osiris
  if [ "${OSIRIS_MODE:-prod}" = dev ]; then
    exec npm run dev -- -H 0.0.0.0 -p 3000
  fi
  local hash
  hash=$(find src public next.config.ts package-lock.json -type f -print0 | sort -z \
    | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
  if [ "$(cat .next/.atlas-build-hash 2>/dev/null)" != "$hash" ]; then
    echo "[atlas] Building Osiris (a few minutes; skipped next start if nothing changed)..."
    if npm run build; then
      echo "$hash" > .next/.atlas-build-hash
    else
      echo "[atlas] Osiris build failed; falling back to the dev server."
      exec npm run dev -- -H 0.0.0.0 -p 3000
    fi
  fi
  exec npm run start -- -H 0.0.0.0 -p 3000
}
osiris &
ui=$!

trap 'kill $engine $ui 2>/dev/null || true' INT TERM
# If either dies, stop the other so the container restarts both.
wait -n $engine $ui
kill $engine $ui 2>/dev/null || true
exit 1
