#!/usr/bin/env bash
# Stage a consistency review of two specs: the branch's own consistency lens and review procedure, and the inputs
# file the run's prepare step would write for each spec, one folder each.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
cp "$plugin/agents/consistency-auditor.md" consistency-auditor.md
cp "$plugin/skills/gauntlet/steps/review.md" review.md
for run in with-decisions without-decisions; do
  mkdir -p "$run"
  cp "$here/$run/gauntlet-inputs.json" "$run/gauntlet-inputs.json"
done
