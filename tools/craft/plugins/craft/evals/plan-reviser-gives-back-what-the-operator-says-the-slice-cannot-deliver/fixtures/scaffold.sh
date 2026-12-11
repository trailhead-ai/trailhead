#!/usr/bin/env bash
# Stage a plan reviser's revise run as the engine dispatches it: the revise procedure and the shared slice
# definitions at the paths the step names them by, the tally package the tasks point at, and the run directory the
# mark step would have filled (plan-inputs.json from the spec and fixtures/inputs.json, revision-inputs.json with
# the operator's reply and the plan as the records hold it), beside an empty attempt folder. The plugin root is
# three directories above this file (fixtures -> <case> -> evals -> plugin); the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
mkdir -p skills/plan/steps skills/_shared run attempt
cp "$plugin/skills/plan/steps/revise.md" skills/plan/steps/revise.md
cp "$plugin/skills/_shared/slice.md" skills/_shared/slice.md
cp -r "$plugin/evals/_lib/tally" tally
"$python" "$plugin/evals/_lib/stage_designer_inputs.py" "$here/spec.md" run --with "$here/inputs.json"
cp "$here/revision-inputs.json" run/revision-inputs.json
