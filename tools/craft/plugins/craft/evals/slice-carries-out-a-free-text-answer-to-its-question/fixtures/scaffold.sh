#!/usr/bin/env bash
# the urgent-entry case's scaffold, plus the confirmation code the seeded question showed, issued where a found_work.py run
# that starts with TMPDIR="$PWD/tmp" looks for its issuance (the runner's own TMPDIR is not the agent's, so the prompt names this one)
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$here/../../slice-asks-before-dropping-an-urgent-entry/fixtures/scaffold.sh"
dir="tmp/craft-confirmations-$(id -u)"
mkdir -p "$dir"
chmod 700 "$dir"
code="confirm-f1-433c4692-0a1b2-3c4d5-6e7f8-9a0b1"
printf '{"entry": "spec/invoice-summary#F1", "at": 1}' > "$dir/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.$code.issued"
chmod 600 "$dir/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.$code.issued"
