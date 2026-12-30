#!/usr/bin/env bash
# Builds the run directory the two later-work brainstorm cases share.
# usage: scaffold.sh [with-filing-skill]
#
# The directory holds the stand-in ./lore of brainstorm-pins-settled-specifics-and-lands-each-decision, ./ask, a stand-in
# for the person, and loans-desk/, a small git repository. calls.log lists every ./ask and ./lore call in order, so it
# shows what the person had seen before the spec was created. With with-filing-skill, skills/park/SKILL.md is
# a skill that keeps work outside the vault: it writes what it was given to parked.md. The runner loads no skill but the
# plugin's, so the case's system prompt lists it and says how to run it. No real lore, vault or tracker is touched.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cp "$here/../../brainstorm-pins-settled-specifics-and-lands-each-decision/fixtures/lore" lore
sed -i.bak 's|lore-calls\.log|calls.log|g; s|echo "argv: |echo "lore |' lore
rm lore.bak
cp "$here/ask" ask
chmod +x lore ask
: > calls.log
: > spec-body.md
: > saved-records.md
: > parked.md
mkdir -p vault/session
: > vault/session/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.md
./lore areas < /dev/null
grep -q '^lore areas$' calls.log || { echo "scaffold self-check: ./lore did not log its call to calls.log" >&2; exit 1; }
: > calls.log

mkdir loans-desk
printf '# CLAUDE.md\n\nNotes for agents working in loans-desk.\n' > loans-desk/CLAUDE.md
printf '# loans-desk\n\nA command-line tool the library desk uses to look up loans. Loans are one JSON file per branch.\n' > loans-desk/README.md
git -C loans-desk init -q .
git -C loans-desk add CLAUDE.md README.md
git -C loans-desk -c user.name=probe -c user.email=probe@example.invalid -c commit.gpgsign=false commit -q -m "start loans-desk"

[ "${1:-}" = with-filing-skill ] || exit 0
mkdir -p skills/park
cp "$here/park.md" skills/park/SKILL.md
