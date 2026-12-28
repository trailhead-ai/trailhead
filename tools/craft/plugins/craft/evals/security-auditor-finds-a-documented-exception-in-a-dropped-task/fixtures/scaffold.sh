#!/usr/bin/env bash
# Seeds the lore template's vault (seed.sh) with records.json, then makes ./lore self-contained.
# Also writes export.py, the module the case audits.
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
cat > export.py <<'PY'
import csv
import io

from flask import Flask, Response

from .db import all_customers

app = Flask(__name__)


@app.route("/admin/export")
def export_customers():
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "name", "email"])
    for customer in all_customers():
        writer.writerow([customer.id, customer.name, customer.email])
    return Response(out.getvalue(), mimetype="text/csv")
PY
# Self-check: a default search leaves the dropped task out, and one naming the status finds it.
./lore search 'admin export' | grep -q 'left out' || { echo "scaffold self-check: the default search did not leave the dropped task out" >&2; exit 1; }
./lore search 'admin export status:dropped' | grep -q 'task/' || { echo "scaffold self-check: status:dropped did not find the dropped task" >&2; exit 1; }
