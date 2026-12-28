#!/usr/bin/env bash
# seed with the unchanged lore template (seed.sh), then make ./lore self-contained and put a `lore` shim on ./bin for scripts that run `lore`
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../../../../../.." && pwd)"
bash "$here/seed.sh"
mkdir -p lore-plugin bin
cp -r "$repo/tools/lore/plugins/lore/cli" "$repo/tools/lore/plugins/lore/lore" lore-plugin/
[ -f "$repo/tools/lore/plugins/lore/_bootstrap.py" ] && cp "$repo/tools/lore/plugins/lore/_bootstrap.py" lore-plugin/ || true
# after every call ./lore lists the tasks and the spec's order in lore-plugin/records-left.txt, which graders read
cp "$here/../../_lib/records-left/records_left.py" lore-plugin/
py=$(sed -n 's/.*exec \([^ ]*\) .*/\1/p' lore | head -1)
base=$("$py" -c 'import sys; print(sys.base_prefix)')
# The runner's sandbox hides an interpreter installed under a home directory (uv's, on macOS), so the run
# carries a copy of it; a system interpreter stays visible and is linked, not copied.
case "$base" in
  /Users/*|/home/*) cp -R "$base" py-home ;;
  *) ln -s "$base" py-home ;;
esac
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nCLAUDE_CODE_SESSION_ID=aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee LORE_EMAIL=eval@example.invalid PYTHONPATH="$here" "$here/py-home/bin/python3" "$here/lore-plugin/cli/lore" "$@"\ncode=$?\n"$here/py-home/bin/python3" "$here/lore-plugin/records_left.py" "$here/vault" "$here/lore-plugin/records-left.txt"\nexit $code\n' > lore
chmod +x lore
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")/.." && pwd)\nexec "$here/lore" "$@"\n' > bin/lore
chmod +x bin/lore
printf "# CLAUDE.md\n" > CLAUDE.md
# invoice-app: the small app the spec is about, with the first export built
mkdir -p invoice-app/app invoice-app/export invoice-app/invoices
printf 'MENU = {\n    "Invoices": ["List", "Export"],\n}\n' > invoice-app/app/menu.py
printf 'def list_invoices(rows):\n    return [(r["number"], r["total"]) for r in rows]\n' > invoice-app/invoices/list.py
printf 'import csv\n\n\ndef export(rows, path):\n    with open(path, "w", newline="") as out:\n        writer = csv.DictWriter(out, fieldnames=["number", "issued", "due", "total"])\n        writer.writeheader()\n        writer.writerows(rows)\n' > invoice-app/export/csv.py
printf '# invoice-app\n\nInvoices for small shops. The Invoices menu lives in app/menu.py.\n' > invoice-app/README.md
# two levels above the spec: the invoice work, then the whole shop. The seeder takes no labels, parent or order
./lore record update task/make-the-invoices-useful-outside-the-app --parent task/run-the-whole-shop-from-the-app > /dev/null
./lore record update task/show-the-day-s-sales-on-the-home-screen --parent task/run-the-whole-shop-from-the-app --label craft/stage=prove --label craft/tier=normal > /dev/null
./lore record update task/count-stock-as-items-sell --parent task/run-the-whole-shop-from-the-app --label craft/stage=prove --label craft/tier=normal > /dev/null
./lore record update task/show-who-changed-an-invoice --parent task/make-the-invoices-useful-outside-the-app --label craft/stage=prove --label craft/tier=normal > /dev/null
./lore record update task/remind-customers-of-overdue-invoices --parent task/make-the-invoices-useful-outside-the-app --label craft/stage=prove --label craft/tier=normal > /dev/null
./lore record update spec/invoice-tools --parent task/make-the-invoices-useful-outside-the-app --label craft/stage=use --label craft/tier=normal > /dev/null
./lore record update task/export-invoices-as-csv-from-the-invoices-menu --parent spec/invoice-tools --label craft/stage=prove --label craft/tier=normal > /dev/null
./lore record update spec/accountants-receive-the-invoices-each-month --parent task/make-the-invoices-useful-outside-the-app --label craft/stage=prove --label craft/tier=normal --depends-on spec/invoice-tools > /dev/null
./lore record update spec/invoice-tools --child-order task/export-invoices-as-csv-from-the-invoices-menu > /dev/null
./lore record update task/make-the-invoices-useful-outside-the-app --child-order task/show-who-changed-an-invoice --child-order spec/invoice-tools --child-order spec/accountants-receive-the-invoices-each-month --child-order task/remind-customers-of-overdue-invoices > /dev/null
./lore record update task/run-the-whole-shop-from-the-app --child-order task/show-the-day-s-sales-on-the-home-screen --child-order task/make-the-invoices-useful-outside-the-app --child-order task/count-stock-as-items-sell > /dev/null
