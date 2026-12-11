#!/usr/bin/env bash
# Stage a plan recommender run as the engine dispatches it: the recommend procedure at the path it is named by, and
# the run directory the brief step would have filled (recommend-inputs.json), beside an empty attempt folder. The
# plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
mkdir -p skills/plan/steps run attempt
cp "$plugin/skills/plan/steps/recommend.md" skills/plan/steps/recommend.md
"$python" "$plugin/evals/_lib/stage_recommender_inputs.py" "$here/inputs.json" run
