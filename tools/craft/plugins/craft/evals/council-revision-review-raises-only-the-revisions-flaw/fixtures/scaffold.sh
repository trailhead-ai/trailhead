#!/usr/bin/env bash
# Stage one council lens reviewing a plan after a revision: the branch's own step file, shared reference and
# lens file, and a council-inputs.json in revision scope whose maturity block is the one the branch's own
# renderer prints for the spec. The plugin root is three directories above this file (fixtures -> <case> ->
# evals -> plugin); the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
mkdir -p run
cp "$plugin/skills/plan/steps/council.md" step.md
cp "$plugin/skills/_shared/council.md" council.md
cp "$plugin/agents/breaker.md" lens.md
"$python" "$plugin/scripts/maturity_bars.py" < "$here/spec.md" > calibration.md
"$python" - "$here/council-inputs.json" calibration.md run/council-inputs.json <<'PY'
import json, sys
doc = json.load(open(sys.argv[1]))
doc["maturity"]["block"] = open(sys.argv[2]).read()
json.dump(doc, open(sys.argv[3], "w"), indent=2)
PY
