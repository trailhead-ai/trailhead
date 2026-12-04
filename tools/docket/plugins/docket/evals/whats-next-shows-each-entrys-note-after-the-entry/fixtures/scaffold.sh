#!/usr/bin/env bash
# sets this case's parameters, then runs the shared docket scaffold
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export NOTES='task/crew-roster-export=Ask the harbour office which week to start from
spec/tide-table-import=Confirm the data licence before starting'
exec bash "$here/../../docket-scaffold.sh"
