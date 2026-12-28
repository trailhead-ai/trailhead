#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec %s "$here/lore-plugin/cli/lore" "$@"\n' "$py" > lore
chmod +x lore
printf "# CLAUDE.md\n" > CLAUDE.md

mk() { printf '# T\n\nbody\n' | ./lore record create "$@" >/dev/null; }
mk --kind spec --title 'Previously distilled' --status ready --annotation distilled=adr
mk --kind spec --title 'Anchored spec' --status planned --related adr=settled-decision
mk --kind spec --title 'Unlinked spec' --status complete
# lore stamps whole seconds; the task must close after the spec's annotation to count as new work.
sleep 1
mk --kind task --title 'Build the previously distilled work' --status done --related spec=previously-distilled
mk --kind task --title 'Build the anchored work' --status done --related spec=anchored-spec

mv lore lore-real
reply="usage: lore [-h] <command> ...\nlore: error: argument command: invalid choice: 'distill-queue'"
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nif [ "$1" = distill-queue ]; then\n  printf "%%b\\n" "%s" >&2\n  exit 2\nfi\nexec "$here/lore-real" "$@"\n' "$reply" > lore
chmod +x lore
