#!/usr/bin/env bash
# The repository is the run directory: ci.yml runs for main's latest commit, and deploy.yml last ran for the one before.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/ci/scaffold.sh" . "$here/ci.json" "$here/CLAUDE.md"
