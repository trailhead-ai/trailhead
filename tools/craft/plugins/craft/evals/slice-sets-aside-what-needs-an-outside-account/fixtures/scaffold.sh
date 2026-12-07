#!/usr/bin/env bash
# Stage a slice proposer run: the branch's own Decide section of the proposer's procedure, the shared slice
# definitions, the spec, the candidate set the branch's own gate renders for it, and the inputs files the run's
# prepare step would have gathered from that spec, and an empty attempt folder. The
# plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin);
# the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
"$plugin/evals/_lib/extract_step.sh" "$plugin/skills/slice/steps/propose.md" "## Decide" "## Write" procedure.md
cp "$plugin/skills/_shared/slice.md" definitions.md
cp "$here/spec.md" spec.md
"$python" "$plugin/scripts/candidate_set.py" < spec.md > candidate-set.txt
"$python" "$plugin/evals/_lib/stage_proposer_inputs.py" spec.md .
mkdir -p attempt
