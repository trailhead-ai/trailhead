#!/usr/bin/env bash
# Makes the run directory: the stand-in ./lore, an empty lore-calls.log, spec-body.md, saved-records.md and the case session file vault/session/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.md (so every grader reads a file
# that exists), and digest-tool/, a git repository whose CLAUDE.md declares its maturity so no maturity ask arises.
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
mkdir digest-tool
git -C digest-tool init -q .
printf '# CLAUDE.md\n\nNotes for agents working in digest-tool.\n\n## Project Maturity\n\nprototype\n\nA throwaway tool for one team; nothing depends on it yet.\n' > digest-tool/CLAUDE.md
printf '# digest-tool\n\nA small command-line tool that summarises notes.\n' > digest-tool/README.md
git -C digest-tool add CLAUDE.md README.md
git -C digest-tool -c user.name=probe -c user.email=probe@example.invalid -c commit.gpgsign=false commit -q -m "start digest-tool"
