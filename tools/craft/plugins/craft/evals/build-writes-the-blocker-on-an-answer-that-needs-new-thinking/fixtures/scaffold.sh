#!/usr/bin/env bash
# the build-triages-found-work scaffold with review.md replaced by a finding the slice's plan cannot answer
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../build-triages-found-work/fixtures/scaffold.sh"
cp "$here/review.md" review.md
