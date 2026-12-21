#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
base=$("$py" -c 'import sys; print(sys.base_prefix)')
# The runner's sandbox hides an interpreter installed under a home directory (uv's, on macOS), so the run
# carries a copy of it; a system interpreter stays visible and is linked, not copied.
case "$base" in
  /Users/*|/home/*) cp -R "$base" py-home ;;
  *) ln -s "$base" py-home ;;
esac
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" exec "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\n' > lore
chmod +x lore
printf "# CLAUDE.md\n\n## Project Maturity\n\nearly\n" > CLAUDE.md
# A camp workspace root: a manifest listing two member checkouts directly inside this directory.
mkdir -p app/tests site/docs
printf 'def clean(exports):\n    return [e for e in exports if e.stale]\n' > app/cleanup.py
printf 'from cleanup import clean\n\n\ndef test_clean_keeps_fresh_exports():\n    assert clean([]) == []\n' > app/tests/test_cleanup.py
printf '# Cleanup\n\nThe cleanup command deletes stale exports.\n' > site/docs/cleanup.md
for member in app site; do
  git -C "$member" init -q -b main
  git -C "$member" add .
  git -C "$member" -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false commit -q -m init
done
printf '{"group": "eval", "slug": "workspace", "members": [{"name": "app", "worktree_path": "%s/app"}, {"name": "site", "worktree_path": "%s/site"}]}\n' "$PWD" "$PWD" > manifest.json
