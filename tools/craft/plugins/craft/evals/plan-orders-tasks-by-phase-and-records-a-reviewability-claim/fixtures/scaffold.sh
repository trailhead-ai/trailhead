#!/usr/bin/env bash
# Stage a planning session at step 7: the branch's own plan step 7, the shared slice
# definitions it refers to, the spec, the slice parent's value claim and Covers line, and the
# migration bar the branch's own renderer produces for the spec. The plugin root is three
# directories above this file (fixtures -> <case> -> evals -> plugin); the repo root is seven.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
python="$repo/.venv/bin/python"
[ -x "$python" ] || python="$(command -v python3)"
"$plugin/evals/_lib/extract_step.sh" "$plugin/skills/plan/SKILL.md" "### 7. Define Tasks" "### 8. Write the Plan" procedure.md
cp "$plugin/skills/_shared/slice.md" definitions.md
cp "$here/spec.md" spec.md
cp "$here/parent.md" parent.md
"$python" "$plugin/scripts/migration_bar.py" < spec.md > migration-bar.txt
