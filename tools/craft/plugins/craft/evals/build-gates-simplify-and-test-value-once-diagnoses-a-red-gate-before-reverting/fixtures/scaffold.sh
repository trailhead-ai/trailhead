#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ARM=red exec bash "$here/../../build-gates-simplify-and-test-value-once/fixtures/scaffold.sh"
