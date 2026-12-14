#!/usr/bin/env bash
# Stage the plan council's synthesizer after a revision-scope pass: the branch's own step file and shared
# reference, and a synthesis-inputs.json in revision scope.
# The plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
mkdir -p run
cp "$plugin/skills/plan/steps/synthesize.md" step.md
cp "$plugin/skills/_shared/council.md" council.md
cp "$here/synthesis-inputs.json" run/synthesis-inputs.json
