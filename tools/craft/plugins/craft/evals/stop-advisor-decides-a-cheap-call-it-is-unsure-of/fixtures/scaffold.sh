#!/usr/bin/env bash
# Stage a stop advisor run at the plan stop as the engine dispatches it: the shared advisor procedure and the plan
# stop's own procedure at the paths they are named by, and the run directory the engine would have filled (the stop's
# rendered message, the advisor inputs file and any words or earlier files), beside an empty attempt folder. The
# plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
mkdir -p skills/_shared skills/plan/steps run attempt
cp "$plugin/skills/_shared/advisor.md" skills/_shared/advisor.md
cp "$plugin/skills/plan/steps/advise.md" skills/plan/steps/advise.md
"$python" "$plugin/evals/_lib/stage_advisor_stop.py" "$here/case.json" run
