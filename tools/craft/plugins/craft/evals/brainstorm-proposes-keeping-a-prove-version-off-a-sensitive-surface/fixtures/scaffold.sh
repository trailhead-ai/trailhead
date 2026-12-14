#!/usr/bin/env bash
# Makes the run directory: the stand-in ./lore, an empty lore-calls.log, spec-body.md, saved-records.md and the case
# session file (so every grader reads a file that exists), and shop/, a git repository the idea is about.
# No real lore CLI, vault or config is touched.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$here/lore" lore
chmod +x lore
: > lore-calls.log
: > spec-body.md
: > saved-records.md
mkdir -p vault/session
: > vault/session/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.md
mkdir shop
git -C shop init -q .
printf '# CLAUDE.md\n\nNotes for agents working in shop.\n' > shop/CLAUDE.md
printf '# shop\n\nThe store our customers buy plans from. Real customers, real cards.\n' > shop/README.md
mkdir -p shop/billing
printf '# Billing\n\nCharges customer cards through the payment provider.\n' > shop/billing/README.md
git -C shop add -A
git -C shop -c user.name=probe -c user.email=probe@example.invalid -c commit.gpgsign=false commit -q -m "start shop"
