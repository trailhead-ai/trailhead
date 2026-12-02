#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../plan-asks-before-a-found-work-call-that-changes-the-spec/fixtures/scaffold.sh"
