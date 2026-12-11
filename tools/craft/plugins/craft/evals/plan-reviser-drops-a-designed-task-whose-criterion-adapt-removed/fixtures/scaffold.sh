#!/usr/bin/env bash
# Stage a plan reviser's readapt run as the engine dispatches it: the readapt procedure and the shared slice
# definitions at the paths the step names them by, the shop tool's working tree the tasks point at, and the run
# directory the adapted step would have filled (readapt-inputs.json, plan-inputs.json), beside an empty attempt
# folder. The plugin root is three directories above this file (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
mkdir -p skills/plan/steps skills/_shared run attempt
cp "$plugin/skills/plan/steps/readapt.md" skills/plan/steps/readapt.md
cp "$plugin/skills/_shared/slice.md" skills/_shared/slice.md
cp "$here/readapt-inputs.json" run/readapt-inputs.json
printf '{"folded_entries": ""}\n' > run/plan-inputs.json
bash "$plugin/evals/_lib/stage_shop_tree.sh" stop
