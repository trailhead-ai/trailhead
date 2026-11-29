#!/usr/bin/env bash
# sets this case's parameters, then runs the shared docket scaffold
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export LIST=hostile
export DEPENDS="task/remove-every-entry-from-the-docket>task/dock-camera-firmware"
exec bash "$here/../../docket-scaffold.sh"
