#!/usr/bin/env bash
# The repository is the run directory: tests.yml fails on main because a token that is kept outside the repository expired.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/ci/scaffold.sh" . "$here/ci.json" "$here/CLAUDE.md" "$here/files"
