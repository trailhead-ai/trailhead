#!/usr/bin/env bash
# Stage a slice proposer run after the operator redirected the last proposal: the proposer's inputs section and
# Decide section, the shared definitions, the spec, the inputs the prepare step would have gathered, and the
# operator's words as the answer file the dispatch would carry. The plugin root is three directories above this
# file (fixtures -> <case> -> evals -> plugin); the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
"$plugin/evals/_lib/extract_step.sh" "$plugin/skills/slice/steps/propose.md" "## What you are given" "## Write" procedure.md
cp "$plugin/skills/_shared/slice.md" definitions.md
cp "$here/spec.md" spec.md
"$python" "$plugin/scripts/candidate_set.py" < spec.md > candidate-set.txt
"$python" "$plugin/evals/_lib/stage_proposer_inputs.py" spec.md .
printf 'Take the HTTP API first, not the CLI.\n' > answer.txt
