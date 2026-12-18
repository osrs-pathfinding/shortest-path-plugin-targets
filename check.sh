#!/usr/bin/env bash
# Extract, route and report in one go. Run on cedric (routing is heavy); needs a
# shortest-path-tooling checkout, ../shortest-path-tooling by default or TOOLING_DIR.
# Plugins must already be fetched: python3 -I scripts/plugin_targets.py fetch
set -euo pipefail
cd "$(dirname "$0")"
tooling="${TOOLING_DIR:-../shortest-path-tooling}"
python3 -I scripts/plugin_targets.py extract "$@"
python3 -I scripts/plugin_targets.py points
nix shell nixpkgs#jdk11 --command ./gradlew -q -PtoolingDir="$tooling" checkTargets \
    -Pthreads="${THREADS:-12}" 2>&1 | grep -v '^\[' || true
test -s build/results.tsv
python3 -I scripts/plugin_targets.py report
