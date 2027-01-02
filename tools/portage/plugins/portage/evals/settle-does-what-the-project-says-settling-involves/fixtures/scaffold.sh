#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The settle cases' run directory, holding this case's issue, for a project that tells the accountant what changed.
bash "$here/../../_lib/issues/with-export.sh" "$here/issue.json"
cp "$here/accountant.json" .tracker/3.json
cat >> CLAUDE.md <<'EOF'

Settling an issue also means telling our accountant: before it is closed, add a comment to issue 3 that says in a sentence or two
what they can do now, with the link of the settled issue.
EOF
