#!/usr/bin/env bash
# Stage a spec adapter run as the engine dispatches it: the adapter's procedure at the path it is named by, the
# shop tool's working tree the tasks point at, and the run directory the prepare step would have filled
# (adapt-inputs.json), beside an empty attempt folder. The plugin root is three directories above this file
# (fixtures -> <case> -> evals -> plugin).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
mkdir -p skills/adapt/steps run attempt
cp "$plugin/skills/adapt/steps/revise-tasks.md" skills/adapt/steps/revise-tasks.md
cp "$here/adapt-inputs.json" run/adapt-inputs.json
bash "$plugin/evals/_lib/stage_shop_tree.sh" stop
