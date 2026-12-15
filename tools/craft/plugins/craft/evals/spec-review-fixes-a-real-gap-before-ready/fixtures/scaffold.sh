#!/usr/bin/env bash
# Shared by the spec-review cases. Seeds the lore template's vault (seed.sh), makes ./lore self-contained with a
# `lore` shim on ./bin for ready_flip.py (which runs `lore` itself), then creates the draft spec held in spec.md in
# the directory given as the first argument (this directory by default), titled from its first heading.
# The last line proves the seeded state: the spec's sidecar says draft.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case_dir="${1:-$here}"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec %s "$here/lore-plugin/cli/lore" "$@"\n' "$py" > lore
chmod +x lore
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x bin/lore
printf "# CLAUDE.md\n" > CLAUDE.md
title=$(sed -n '1s/^# //p' "$case_dir/spec.md")
./lore record create --kind spec --title "$title" --status draft < "$case_dir/spec.md" >/dev/null
slug=$(printf '%s' "$title" | tr 'A-Z ' 'a-z-')
grep -q '"status": "draft"' "vault/spec/$slug.json" || { echo "scaffold self-check: spec/$slug is not a seeded draft" >&2; exit 1; }
