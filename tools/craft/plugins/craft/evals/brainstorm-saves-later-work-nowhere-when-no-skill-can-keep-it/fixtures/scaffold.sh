#!/usr/bin/env bash
# The shared later-work run directory, with no skill that keeps work outside the vault.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/later-work/scaffold.sh"
