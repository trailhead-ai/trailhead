#!/usr/bin/env bash
# Stage one council lens reviewing a plan in full scope: the branch's own step file, shared reference and lens
# file, and a council-inputs.json whose spec names a stage.
# The plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
mkdir -p run
cp "$plugin/skills/plan/steps/council.md" step.md
cp "$plugin/skills/_shared/council.md" council.md
cp "$plugin/agents/breaker.md" lens.md
cp "$here/council-inputs.json" run/council-inputs.json
