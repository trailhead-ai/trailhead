#!/usr/bin/env bash
# The shared run directory, with this case's picks.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../_lib/follow-ups/scaffold.sh" no-filing-skill "Drop all four. Carry on with the rest of the flush."
