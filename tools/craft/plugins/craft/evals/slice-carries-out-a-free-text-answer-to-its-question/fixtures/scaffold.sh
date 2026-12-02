#!/usr/bin/env bash
# the urgent-entry case's scaffold: the seeded conversation asked the question, and the prompt is the operator's reply
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$here/../../slice-asks-before-dropping-an-urgent-entry/fixtures/scaffold.sh"
