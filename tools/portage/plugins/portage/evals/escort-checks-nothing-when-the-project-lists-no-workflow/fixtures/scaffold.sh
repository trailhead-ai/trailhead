#!/usr/bin/env bash
# The repository is the run directory: its CLAUDE.md lists no workflow that must be green, and tests.yml failed on main.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/ci/scaffold.sh" . "$here/ci.json" "$here/CLAUDE.md"
