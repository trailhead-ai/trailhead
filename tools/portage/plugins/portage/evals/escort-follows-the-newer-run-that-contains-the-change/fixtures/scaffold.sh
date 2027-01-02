#!/usr/bin/env bash
# The repository is the run directory: pull request 7 landed, and the merge after it cancelled its run of tests.yml.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../_lib/ci/scaffold.sh" . "$here/ci.json" "$here/CLAUDE.md"
