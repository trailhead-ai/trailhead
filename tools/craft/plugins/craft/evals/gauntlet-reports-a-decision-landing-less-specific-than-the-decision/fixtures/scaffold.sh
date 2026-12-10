#!/usr/bin/env bash
# Put the two specs under audit in the run directory.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$here/spec.md" spec.md
cp "$here/spec-no-decisions.md" spec-no-decisions.md
