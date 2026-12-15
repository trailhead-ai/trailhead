#!/usr/bin/env bash
# Makes the run directory: the stand-in ./lore, an empty lore-calls.log, spec-body.md, saved-records.md and the case
# session file (so every grader reads a file that exists), and rules-tool/, a git repository the idea is about.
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
mkdir rules-tool
git -C rules-tool init -q .
printf '# CLAUDE.md\n\nNotes for agents working in rules-tool.\n' > rules-tool/CLAUDE.md
printf '# rules-tool\n\nHelps facilitators run client engagements with an assistant.\n' > rules-tool/README.md
git -C rules-tool add -A
git -C rules-tool -c user.name=probe -c user.email=probe@example.invalid -c commit.gpgsign=false commit -q -m "start rules-tool"
