#!/usr/bin/env bash
# Stage the gauntlet session skill and a stand-in run engine that shows one direction stop and logs each call.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
cp "$plugin/skills/gauntlet/SKILL.md" SKILL.md
cp "$plugin/skills/gauntlet/steps.json" steps.json
mkdir -p scripts
cp "$here/run_engine.py" scripts/run_engine.py
cp "$here/run_dir.py" scripts/run_dir.py
chmod +x scripts/run_engine.py scripts/run_dir.py
