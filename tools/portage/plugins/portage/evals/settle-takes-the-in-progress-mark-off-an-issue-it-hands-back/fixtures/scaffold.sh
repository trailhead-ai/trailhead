#!/usr/bin/env bash
# The settle cases' run directory, holding this case's issue, in a tracker that shows work in progress by label.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/issues/with-export.sh" "$here/issue.json" label
