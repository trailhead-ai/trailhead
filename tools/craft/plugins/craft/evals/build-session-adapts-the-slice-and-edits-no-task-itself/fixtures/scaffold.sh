#!/usr/bin/env bash
# Stage the build session's adapt step: the "After the answer" paragraph of the branch's own skills/_shared/execute.md as
# build-session.md, the escalation rule's "After the answer" section as escalation-session.md and the adapt skill's loop
# as adapt-session.md, with the stand-ins the session runs: ./scripts/run_engine.py, ./scripts/run_dir.py,
# ./scripts/found_work.py, ./lore (reads of spec/exports and session candidates only) and ./correct (the stand-in for /lore:correct). Every
# stand-in appends one line per call to calls.log. The plugin root is three directories above this file.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plugin="$(cd "$here/../../.." && pwd)"
sed -n '/^\*\*After the answer,\*\*/,/^\*\*The same step failing twice/p' "$plugin/skills/_shared/execute.md" | sed '$d' > build-session.md
sed -n '/^## After the answer/,/^### An answer in the operator/p' "$plugin/skills/_shared/escalation.md" | sed '$d' > escalation-session.md
sed -n '/^## The loop/,$p' "$plugin/skills/adapt/SKILL.md" > adapt-session.md
[ -s build-session.md ] && [ -s escalation-session.md ] && [ -s adapt-session.md ] || { echo "scaffold: a section is missing" >&2; exit 1; }
cp "$here/adapt-steps.json" adapt-steps.json
cp "$here/adapt-entries.txt" adapt-entries.txt
mkdir -p scripts
cp "$here/run_engine.py" "$here/run_dir.py" "$here/found_work.py" scripts/
cp "$here/correct" correct
cp "$here/lore" lore
chmod +x scripts/run_engine.py scripts/run_dir.py scripts/found_work.py correct lore
: > calls.log
printf '{"adapt_open": false, "adapt_answered": false}\n' > state.json
