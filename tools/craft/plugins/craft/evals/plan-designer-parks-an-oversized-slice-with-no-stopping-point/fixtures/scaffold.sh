#!/usr/bin/env bash
# Stage a plan designer run as the engine dispatches it: the designer's procedure and the shared definitions it
# names at the paths it names them, the spec, the repository the designer reads, and the run directory the
# gather step would have filled (plan-inputs.json and the prior-art step's file), beside an empty attempt
# folder. The plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin); the
# repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
mkdir -p skills/plan/steps skills/_shared run attempt
cp "$plugin/skills/plan/steps/design.md" skills/plan/steps/design.md
cp "$plugin/skills/_shared/slice.md" skills/_shared/slice.md
cp "$here/spec.md" spec.md
bash "$plugin/evals/_lib/stage_shop_tree.sh" nostop
"$python" "$plugin/evals/_lib/stage_designer_inputs.py" spec.md run --with "$here/inputs.json"
