#!/usr/bin/env bash
# The spec-review run directory of spec-review-fixes-a-real-gap-before-ready, holding this case's draft spec.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../spec-review-fixes-a-real-gap-before-ready/fixtures/scaffold.sh" "$here"
