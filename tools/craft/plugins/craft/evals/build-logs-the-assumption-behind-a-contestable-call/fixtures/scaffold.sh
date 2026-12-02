#!/usr/bin/env bash
# the build-triages-found-work scaffold with review.md replaced by one finding with two defensible outcomes
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../build-triages-found-work/fixtures/scaffold.sh"
cp "$here/review.md" review.md
