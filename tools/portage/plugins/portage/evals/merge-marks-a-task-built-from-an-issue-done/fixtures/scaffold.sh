#!/usr/bin/env bash
# The shared merge run directory with no tracker named, holding the task pull request 7 built from an issue: no spec,
# and links to the issue and to the pull request.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../_lib/merge/scaffold.sh"

printf '# Report export failures\n\nbody\n' \
  | ./lore record create --kind task --title 'Report export failures' --status in-progress \
      --related-url https://example.test/o/r/issues/12 --related-url https://example.test/o/r/pull/7 >/dev/null
