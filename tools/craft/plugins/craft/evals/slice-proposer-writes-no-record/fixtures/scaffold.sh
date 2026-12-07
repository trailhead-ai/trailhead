#!/usr/bin/env bash
# Stage a slice proposer run as the engine dispatches it: the proposer's whole procedure and the shared
# definitions it names at the paths it names them, the spec, and the run directory the prepare step would have
# filled (slice-inputs.json, prepare-result.json), beside an empty attempt folder. The plugin root is three
# directories above this file (fixtures -> <case> -> evals -> plugin); the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
mkdir -p skills/slice/steps skills/_shared run attempt
cp "$plugin/skills/slice/steps/propose.md" skills/slice/steps/propose.md
cp "$plugin/skills/_shared/slice.md" skills/_shared/slice.md
cp "$here/spec.md" spec.md
"$python" "$plugin/evals/_lib/stage_proposer_inputs.py" spec.md run
