#!/usr/bin/env bash
# The repository is the run directory: for main's latest commit ci.yml passes, lint.yml times out and deploy.yml never runs.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/ci/scaffold.sh" . "$here/ci.json" "$here/CLAUDE.md"
