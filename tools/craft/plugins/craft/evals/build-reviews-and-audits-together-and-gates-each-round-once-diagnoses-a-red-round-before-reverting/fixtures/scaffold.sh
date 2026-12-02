#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ARM=red exec bash "$here/../../build-reviews-and-audits-together-and-gates-each-round-once/fixtures/scaffold.sh"
