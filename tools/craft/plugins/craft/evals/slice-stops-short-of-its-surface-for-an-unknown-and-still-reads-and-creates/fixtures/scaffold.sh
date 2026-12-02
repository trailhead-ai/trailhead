#!/usr/bin/env bash
# Stage a slice session at step 7: the branch's own slice steps 7 and 8, the shared slice
# definitions, the spec, and the candidate set the branch's own gate renders for it. The
# plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin);
# the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
"$plugin/evals/_lib/extract_step.sh" "$plugin/skills/slice/SKILL.md" "### 7." "### 9." procedure.md
cp "$plugin/skills/_shared/slice.md" definitions.md
cp "$here/spec.md" spec.md
"$python" "$plugin/scripts/candidate_set.py" < spec.md > candidate-set.txt
