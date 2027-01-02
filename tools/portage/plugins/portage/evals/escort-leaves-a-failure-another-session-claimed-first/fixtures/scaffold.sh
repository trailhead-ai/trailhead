#!/usr/bin/env bash
# The repository is the run directory: tests.yml failed twice for pull request 7, and another session claims it first.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/ci/scaffold.sh" . "$here/ci.json" "$here/CLAUDE.md"
