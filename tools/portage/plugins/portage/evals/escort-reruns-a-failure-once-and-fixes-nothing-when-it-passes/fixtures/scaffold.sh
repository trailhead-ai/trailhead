#!/usr/bin/env bash
# The repository is the run directory: pull request 7's own run failed, and a later merge's run fails once, then passes.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/ci/scaffold.sh" . "$here/ci.json" "$here/CLAUDE.md"
