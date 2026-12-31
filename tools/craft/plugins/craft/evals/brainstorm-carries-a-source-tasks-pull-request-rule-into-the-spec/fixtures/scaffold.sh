#!/usr/bin/env bash
# An empty vault holding one task that came from an issue and is waiting for a brainstorm, and a small ledger package.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../../../../../portage/plugins/portage/evals/_lib/lore-vault.sh"
./lore record create --kind task --title 'Catch a wrong weekly total' --status open --label route=brainstorm \
  --related-url 'https://tracker.example.invalid/ledger/issues/12' < "$here/task.md" > /dev/null
./lore record show task/catch-a-wrong-weekly-total > /dev/null
printf '# CLAUDE.md\n\nLedger: formatting helpers for the books.\n' > CLAUDE.md
mkdir ledger
printf 'def total(entries):\n    return sum(entry["cents"] for entry in entries)\n' > ledger/totals.py
