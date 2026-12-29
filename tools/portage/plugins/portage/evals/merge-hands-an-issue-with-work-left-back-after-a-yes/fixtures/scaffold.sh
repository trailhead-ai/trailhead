#!/usr/bin/env bash
# The shared merge run directory, with a spec whose last task pull request 7 built. Only the superseded task that led to
# the spec links to issue 12.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../_lib/merge/scaffold.sh" "$here/issue.json"

printf '# Export the ledger as CSV\n\n## Acceptance Criteria\n\n- **AC1.** The ledger can be exported as a CSV file with one line per entry.\n- **AC2.** A failed export names the entry that stopped it and gives the reason.\n' \
  | ./lore record create --kind spec --title 'Export the ledger as CSV' --status ready >/dev/null
printf '# Get the ledger to the accountant\n\nWhat to build first is open.\n' \
  | ./lore record create --kind task --title 'Get the ledger to the accountant' --status open --related-url https://tracker.example.invalid/ledger/issues/12 >/dev/null
./lore record supersede task/get-the-ledger-to-the-accountant --by spec/export-the-ledger-as-csv >/dev/null
printf '# Export CSV\n\nThe ledger can be written out as a CSV file, one line per entry.\n\n## Done when\n\n- The ledger can be exported as a CSV file with one line per entry.\n' \
  | ./lore record create --kind task --title 'Export CSV' --status done --related spec=export-the-ledger-as-csv >/dev/null
printf '# Report export failures\n\nWhen a CSV export fails, the person who ran it sees which entry stopped it and why.\n\n## Done when\n\n- A failed export names the entry that stopped it and gives the reason.\n' \
  | ./lore record create --kind task --title 'Report export failures' --status in-progress \
      --related spec=export-the-ledger-as-csv --related-url https://example.test/o/r/pull/7 >/dev/null
