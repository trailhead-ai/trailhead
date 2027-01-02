#!/usr/bin/env bash
# The repository is the run directory: pull request 7 broke main, and every run of tests.yml fails the same way.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/ci/scaffold.sh" . "$here/ci.json" "$here/CLAUDE.md" "$here/files"
