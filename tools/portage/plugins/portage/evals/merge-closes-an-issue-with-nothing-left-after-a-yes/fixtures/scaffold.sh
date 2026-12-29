#!/usr/bin/env bash
# The shared merge run directory, with a spec whose only task pull request 7 built. Only the superseded task that led to
# the spec links to issue 12.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../_lib/merge/scaffold.sh" "$here/issue.json"

printf '# Say why an export failed\n\n## Acceptance Criteria\n\n- **AC1.** A failed export names the entry that stopped it and gives the reason.\n' \
  | ./lore record create --kind spec --title 'Say why an export failed' --status ready >/dev/null
printf '# A failed export does not say what went wrong\n\nWhat to show is open.\n' \
  | ./lore record create --kind task --title 'Failed exports say nothing' --status open --related-url https://tracker.example.invalid/ledger/issues/12 >/dev/null
./lore record supersede task/failed-exports-say-nothing --by spec/say-why-an-export-failed >/dev/null
printf '# Report export failures\n\nWhen a CSV export fails, the person who ran it sees which entry stopped it and why.\n\n## Done when\n\n- A failed export names the entry that stopped it and gives the reason.\n' \
  | ./lore record create --kind task --title 'Report export failures' --status in-progress \
      --related spec=say-why-an-export-failed --related-url https://example.test/o/r/pull/7 >/dev/null
