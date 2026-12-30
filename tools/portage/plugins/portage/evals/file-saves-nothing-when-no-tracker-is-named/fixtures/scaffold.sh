#!/usr/bin/env bash
# The shared run directory with no tracker named, holding this case's issue.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/issues/scaffold.sh" "$here/issue.json" no-tracker
