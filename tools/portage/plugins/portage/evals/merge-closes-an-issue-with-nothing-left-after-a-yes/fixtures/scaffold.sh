#!/usr/bin/env bash
# The shared merge run directory, with one task and no spec: pull request 7 built it, and it links to issue 12.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../_lib/merge/scaffold.sh" "$here/issue.json"

printf '# Report export failures\n\nWhen a CSV export fails, the person who ran it sees which entry stopped it and why.\n\n## Done when\n\n- A failed export names the entry that stopped it and gives the reason.\n' \
  | ./lore record create --kind task --title 'Report export failures' --status in-progress \
      --related-url https://tracker.example.invalid/ledger/issues/12 --related-url https://example.test/o/r/pull/7 >/dev/null
