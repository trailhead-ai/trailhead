#!/usr/bin/env bash
# sets this case's parameters, then runs the shared docket scaffold
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export NOTES='task/dock-camera-firmware=Waiting for the supplier to confirm the firmware version'
exec bash "$here/../../docket-scaffold.sh"
