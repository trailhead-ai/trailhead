#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The settle cases' run directory, holding this case's issue and the lessons staged for it, with a vault that saves nothing.
exec bash "$here/../../_lib/issues/staged-lessons.sh" "$here/issue.json" vault-refuses
