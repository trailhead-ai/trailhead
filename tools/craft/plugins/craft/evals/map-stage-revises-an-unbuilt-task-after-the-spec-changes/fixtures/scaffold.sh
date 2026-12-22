#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), then make ./lore self-contained and put a `lore` shim on ./bin for scripts that run `lore`
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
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
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x bin/lore
printf "# CLAUDE.md\n" > CLAUDE.md
# invoice-app: the small app the spec is about
mkdir -p invoice-app/app invoice-app/export invoice-app/print invoice-app/invoices
printf 'MENU = {\n    "Invoices": ["List"],\n}\n' > invoice-app/app/menu.py
printf 'def list_invoices(rows):\n    return [(r["number"], r["total"]) for r in rows]\n' > invoice-app/invoices/list.py
printf '' > invoice-app/export/__init__.py
printf '' > invoice-app/print/__init__.py
printf '# invoice-app\n\nInvoices for small shops. The Invoices menu lives in app/menu.py.\n' > invoice-app/README.md
# both tasks carry their stage and only the built one its tier: the print task was mapped before tiers were labels; the seeder takes no labels
./lore record update task/export-invoices-as-csv-from-the-invoices-menu --label craft/stage=prove --label craft/tier=normal > /dev/null
./lore record update task/print-an-invoice-from-the-invoices-menu --label craft/stage=prove > /dev/null
