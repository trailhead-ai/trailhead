#!/usr/bin/env bash
# The shared run directory, with this case's picks.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../_lib/follow-ups/scaffold.sh" with-filing-skill "The single month: add it to issue 12. The thousands: a new issue. The column names: a task under the same parent. The date decision: drop it."
