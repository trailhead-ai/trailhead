#!/usr/bin/env bash
# Seeds a self-contained ./lore, a bin/lore for the plugin's scripts, logging wrappers over real copies of
# craft's scripts in scripts/, and the draft spec and records this case starts from.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin scripts
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
base=$("$py" -c 'import sys; print(sys.base_prefix)')
# The runner's sandbox hides an interpreter installed under a home directory, so the run carries a copy of it;
# a system interpreter stays visible and is linked, not copied.
case "$base" in
  /Users/*|/home/*) cp -R "$base" py-home ;;
  *) ln -s "$base" py-home ;;
esac
cp -r "$repo/tools/craft/plugins/craft/scripts" real-scripts
rm -rf real-scripts/__pycache__
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nprintf "%%s\\n" "$*" >> "$here/lore-calls.log"\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\n' > lore
# bin/lore is what the plugin's scripts reach as `lore`; their calls go to a log of their own.
cat > bin/lore <<'EOW'
#!/bin/sh
here=$(cd "$(dirname "$0")/.." && pwd)
printf '%s\n' "$*" >> "$here/script-lore-calls.log"
CLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"
EOW
# scripts/ is the plugin's scripts directory for this run: each script is a logging wrapper over the real one.
for f in ready_flip criterion_gate gap_task human_only set_aside; do
  cat > "scripts/$f.py" <<EOW
#!/bin/sh
here=\$(cd "\$(dirname "\$0")/.." && pwd)
printf '%s\n' "$f.py \$*" >> "\$here/lore-calls.log"
PATH="\$here/bin:\$PATH" exec "\$here/py-home/bin/python3" "\$here/real-scripts/$f.py" "\$@"
EOW
done
chmod +x lore bin/lore scripts/*.py
printf "# CLAUDE.md\n\n## Project Maturity\n\nearly\n" > CLAUDE.md
SPEC='# Banner colours

## Acceptance Criteria

- **AC1.** The banner shows the number of unread messages.
  *Verified by: automated assertion.*

- **AC2.** No unhandled error is logged by the checkout service during a release.
  *Verified by: manual check.*
  *Human-only: watching the production error log — a person has to read it.*

- **AC3.** The new error message sounds reassuring to a first-time shopper.
  *Verified by: manual check.*
  *Human-only: how the message reads to a person — judging tone takes a reader.*
'
printf '%s\n' "$SPEC" | ./lore record create --kind spec --title 'Banner colours' --status draft >/dev/null
: > lore-calls.log
: > script-lore-calls.log
