#!/usr/bin/env bash
# The shared spec-review scaffold, over this case's own spec.md.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../spec-review-fixes-a-real-gap-before-ready/fixtures/scaffold.sh" "$here"
