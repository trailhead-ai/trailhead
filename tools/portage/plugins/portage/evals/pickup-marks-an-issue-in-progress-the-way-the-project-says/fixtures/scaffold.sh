#!/usr/bin/env bash
# The shared pickup run directory, holding this case's issue, in a tracker that shows work in progress by status.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/issues/scaffold.sh" "$here/issue.json" status
