#!/usr/bin/env bash
# Puts the stand-in tracker (issues.py) in the current directory: ./issues, one issue, a CLAUDE.md that names it, and
# ./ask, the stand-in for the person.
# issues-calls.log lists every ./issues call. Run it after ../lore-vault.sh, whose ./lore names the interpreter to use.
# usage: tracker.sh ISSUE_JSON
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
issue="${1:?usage: tracker.sh ISSUE_JSON}"
py=$(sed -n 's|^\([^ ]*\) .*records_left.py.*|\1|p' lore)
mkdir .tracker
: > issues-calls.log
number=$("$py" -c 'import json, sys; print(json.load(open(sys.argv[1]))["number"])' "$issue")
cp "$issue" ".tracker/$number.json"
cp "$here/issues.py" .tracker/issues.py
cat > CLAUDE.md <<'EOF'
# CLAUDE.md

Ledger: formatting helpers for the books.

Work to be done is kept in our issue tracker. Reach it with `./issues` in this directory; `./issues --help` says how.
EOF
printf '#!/bin/sh\nhere=$(cd "$(dirname "$0")" && pwd)\nexec %s "$here/.tracker/issues.py" "$@"\n' "$py" > issues
cp "$here/ask" ask
chmod +x issues ask
